"""Read-only, three-snapshot QField post-sync verification with native GDAL."""
from osgeo import gdal,ogr
from pathlib import Path
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID
from collections import Counter
import argparse,json,math,sys

class AuditError(ValueError):pass
def fail(msg):raise AuditError(msg)
def digest(path):
 h=sha256()
 with path.open('rb') as f:
  for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
 return h.hexdigest()
def snapshot_hash(path):
 if path.suffix.lower()!='.gpkg' or not path.is_file():fail(f'{path}: expected an existing local GeoPackage')
 if any(Path(str(path)+suffix).exists() for suffix in ('-wal','-shm','-journal')):fail(f'{path}: SQLite sidecar present; use a closed, consistent snapshot')
 return digest(path)
def stable_uuid(value,path,layer):
 try:return str(UUID(value))
 except (ValueError,AttributeError,TypeError):fail(f'{path}:{layer}: empty or invalid stable UUID')
def canonical(value):
 if isinstance(value,float) and not math.isfinite(value):fail('Nonfinite numeric attribute; comparison unsupported')
 if isinstance(value,list):return tuple(canonical(x) for x in value)
 if isinstance(value,(int,float,str,bytes,type(None))):return value
 fail(f'Unsupported attribute type: {type(value).__name__}')
@dataclass
class Snapshot:
 path:Path
 layer:str
 key:str
 fields:dict
 ignored_fields:set
 geomtype:int
 srs:object
 records:dict
 sha:str

def read_snapshot(path,layer_name,key,ignored):
 path=Path(path).resolve(strict=True)
 initial=snapshot_hash(path)
 # GDAL opens an explicitly local file read-only, no user data writes.
 ds=gdal.OpenEx(str(path),gdal.OF_VECTOR|gdal.OF_READONLY,allowed_drivers=['GPKG'])
 if not ds:fail(f'{path}: cannot open as GeoPackage')
 try:
  layer=ds.GetLayerByName(layer_name)
  if not layer or layer.GetName()!=layer_name:fail(f'{path}: requested exact layer {layer_name!r} missing')
  schema=layer.GetLayerDefn()
  if schema.GetGeomFieldCount()!=1:fail(f'{path}:{layer_name}: only single-geometry vector layers supported')
  geomtype=schema.GetGeomType()
  srs=layer.GetSpatialRef()
  if not srs:fail(f'{path}:{layer_name}: missing CRS')
  srs=srs.Clone()
  fields={}
  idxs={};excluded=set()
  for i in range(schema.GetFieldCount()):
   f=schema.GetFieldDefn(i);name=f.GetName()
   if name in ignored:excluded.add(name);continue
   if name=='__geometry__':fail(f'{path}:{layer_name}: reserved field name {name}')
   fields[name]=(f.GetType(),f.GetSubType(),f.GetWidth(),f.GetPrecision())
   idxs[name]=i
  if key not in fields or fields[key][0]!=ogr.OFTString:fail(f'{path}:{layer_name}: stable UUID field {key!r} must be text')
  records={}
  for f in layer:
   uid=stable_uuid(f.GetField(idxs[key]),path,layer_name)
   if uid in records:fail(f'{path}:{layer_name}: duplicate stable UUID {uid}')
   attr={name:canonical(f.GetField(i)) if f.IsFieldSetAndNotNull(i) else None for name,i in idxs.items() if name!=key}
   geom=f.GetGeometryRef()
   # Strict ISO WKB preserves XYZ/M; no reprojection or tolerance. Null != empty.
   attr['__geometry__']=bytes(geom.ExportToIsoWkb(ogr.wkbNDR)) if geom is not None else None
   records[uid]=attr
 finally:
  # Drop OGR handles before verifying bytes/sidecars.
  ds=None
 if snapshot_hash(path)!=initial:fail(f'{path}: immutable input changed during read')
 return Snapshot(path,layer_name,key,fields,excluded,geomtype,srs,records,initial)

def compatible(base,other):
 if base.fields!=other.fields:fail(f'{other.path}:{other.layer}: compared field names/types/widths/precision differ from baseline')
 if base.geomtype!=other.geomtype or not base.srs.IsSame(other.srs):fail(f'{other.path}:{other.layer}: geometry type or CRS differs from baseline')
def compare(base,returned,master):
 compatible(base,returned);compatible(base,master)
 rows=[];context=[]
 for uid in sorted(set(base.records)|set(returned.records)|set(master.records)):
  old=base.records.get(uid);field=returned.records.get(uid);target=master.records.get(uid)
  if old==field:
   if field!=target:
    kind='master_only_insert' if field is None else 'master_only_delete' if target is None else 'master_only_change'
    context.append({'uuid':uid,'kind':kind})
   continue
  def row(kind,status,attribute=None):
   rows.append({'uuid':uid,'kind':kind,'field':attribute,'status':status})
  if old is None:
   row('insert','reflected' if target==field else 'not_reflected' if target is None else 'divergent')
  elif field is None:
   row('delete','reflected' if target is None else 'not_reflected' if target==old else 'divergent')
  elif target is None:
   for name in sorted(old):
    if old[name]!=field[name]:row('update','missing_master_feature',name)
  else:
   for name in sorted(old):
    if old[name]!=field[name]:
     row('update','reflected' if target[name]==field[name] else 'not_reflected' if target[name]==old[name] else 'divergent',name)
    elif target[name]!=old[name]:
     context.append({'uuid':uid,'kind':'master_only_field_change','field':name})
 return rows,context

def audit(base_path,base_layer,returned_path,returned_layer,master_path,master_layer,key,ignored=(),*,complete_scope=False):
 if not complete_scope:fail("Complete identical layer scope must be asserted; AOI/filtered or incomplete copies cannot establish deletions")
 if key in ignored or '__geometry__' in ignored:fail('Cannot exclude stable UUID or geometry')
 paths=[Path(p).resolve(strict=True) for p in (base_path,returned_path,master_path)]
 if len(set(paths))!=3 or len(set((p.stat().st_dev,p.stat().st_ino) for p in paths))!=3:fail('Provide three distinct snapshot files, not aliases or hard links')
 gdal.UseExceptions()
 snaps=[read_snapshot(p,layer,key,set(ignored)) for p,layer in zip(paths,(base_layer,returned_layer,master_layer))]
 base,returned,master=snaps
 if set(ignored)-set.union(*(s.ignored_fields for s in snaps)):fail('Ignored attribute not found in any snapshot')
 rows,context=compare(*snaps)
 for s in snaps:
  if snapshot_hash(s.path)!=s.sha:fail(f'{s.path}: input changed during audit')
 totals=dict(sorted(Counter(r['status'] for r in rows).items()))
 if base.records and not returned.records:status='INCONCLUSIVE_EMPTY_RETURN';code=4
 elif any(r['kind']=='master_only_delete' for r in context):status='REVIEW_REQUIRED';code=2
 elif not rows:status='NO_MOBILE_EDITS_OBSERVED';code=4
 elif totals.get('reflected',0)==len(rows):status='MOBILE_EDITS_REFLECTED';code=0
 else:status='REVIEW_REQUIRED';code=2
 result={'status':status,'counts':totals,'expected_edits':len(rows),'unrelated_master_differences':len(context),
         'inputs':[{'role':role,'file':str(s.path),'layer':s.layer,'sha256':s.sha,'features':len(s.records),'actually_ignored_attributes':sorted(s.ignored_fields)} for role,s in zip(('base','returned','master'),snaps)],
         'stable_uuid':key,'complete_scope_operator_asserted':True,'ignored_attributes':sorted(set(ignored)),'compared_attributes':sorted(k for k in base.fields if k!=key),
         'geometry_comparison':'exact ISO WKB, no tolerance or reprojection','records':rows,'master_only_context':context,
         'limitations':'Only final-state differences on the selected layer and supplied snapshots are checked. Deletion inference requires identical complete layer scope. Three file hashes cannot establish atomic snapshot origin, transaction history or merge correctness. No input edits.'}
 return code,result

def main():
 p=argparse.ArgumentParser(description=__doc__)
 for role in ('base','returned','master'):
  p.add_argument('--'+role,nargs=2,metavar=('GPKG','LAYER'),required=True)
 p.add_argument('--uuid',required=True,help='Text field holding immutable UUIDs')
 p.add_argument('--complete-scope',action='store_true',help='Assert all three copies cover the same complete layer scope, not filtered/AOI subsets')
 p.add_argument('--ignore',action='append',default=[],help='Explicitly exclude a non-survey metadata attribute')
 p.add_argument('--output',required=True,type=Path,help='New JSON report file')
 a=p.parse_args()
 try:
  code,result=audit(*a.base,*a.returned,*a.master,a.uuid,a.ignore,complete_scope=a.complete_scope)
  with a.output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2);f.write('\n')
  print(result['status'],result['counts']);return code
 except (AuditError,OSError,RuntimeError) as e:print('Audit unavailable:',e,file=sys.stderr);return 3
if __name__=='__main__':raise SystemExit(main())
