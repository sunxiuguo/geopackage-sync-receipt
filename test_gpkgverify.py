import unittest,tempfile,sys,subprocess,json
from pathlib import Path
from osgeo import ogr
from fixture import generate,create,row,uid
from gpkgverify import audit,AuditError,digest

class NativeAudit(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.r=generate(Path(self.tmp.name)/'fixtures')
 def tearDown(self):self.tmp.cleanup()
 def args(self,m='master-faulted.gpkg',mobile='mobile.gpkg',master_layer='survey'):
  return (self.r/'base.gpkg','survey',self.r/mobile,'survey_offline',self.r/m,master_layer,'survey_uuid')
 def cli(self,m='master-faulted.gpkg',mobile='mobile.gpkg',out='receipt.json',additional=(),complete_scope=True):
  a=self.args(m,mobile);p=Path(self.tmp.name)/out
  r=subprocess.run([sys.executable,str(Path(__file__).with_name('gpkgverify.py')),'--base',str(a[0]),a[1],'--returned',str(a[2]),a[3],'--master',str(a[4]),a[5],'--uuid',a[6],'--output',str(p),*(['--complete-scope'] if complete_scope else []),*additional],capture_output=True,text=True)
  return r,p
 def test_native_cli_outcomes_and_bytes(self):
  before={p.name:digest(p) for p in self.r.glob('*.gpkg')}
  a,p=self.cli()
  self.assertEqual(a.returncode,2,a.stderr);d=json.loads(p.read_text())
  self.assertEqual(d['expected_edits'],11);self.assertEqual(d['counts'],{'divergent':2,'missing_master_feature':1,'not_reflected':2,'reflected':6})
  seen={(x['uuid'],x['kind'],x['field']):x['status'] for x in d['records']}
  cases=[(1,'update','status','reflected'),(2,'update','status','not_reflected'),(3,'update','__geometry__','missing_master_feature'),(4,'delete',None,'reflected'),(5,'delete',None,'divergent'),(7,'insert',None,'reflected'),(8,'insert',None,'not_reflected'),(9,'insert',None,'divergent'),(11,'update','__geometry__','reflected'),(12,'update','reading','reflected'),(12,'update','__geometry__','reflected')]
  for n,kind,field,status in cases:self.assertEqual(seen[(uid(n),kind,field)],status)
  self.assertNotIn('desk conflict',p.read_text());self.assertNotIn('desk change',p.read_text())
  self.assertEqual({x['uuid'] for x in d['master_only_context']},{uid(1),uid(10),uid(13)})
  b,q=self.cli('master-clean.gpkg',out='clean.json')
  self.assertEqual(b.returncode,0,b.stderr)
  self.assertEqual(json.loads(q.read_text())['counts'],{'reflected':11})
  self.assertEqual(before,{p.name:digest(p) for p in self.r.glob('*.gpkg')})
  self.assertEqual(set(self.r.iterdir()),{self.r/k for k in before})
 def test_equivalent_geometry_and_uuid_ignoring_fid(self):
  # Different integer FIDs/native layer names; entire expected set still reflected.
  _,d=audit(*self.args('master-clean.gpkg'),complete_scope=True)
  self.assertEqual(d['counts'],{'reflected':11});self.assertEqual(d['geometry_comparison'],'exact ISO WKB, no tolerance or reprojection')
 def test_duplicate_uuid(self):
  create(self.r/'dupe.gpkg',{1:row()},layer='survey',duplicate=1)
  r,p=self.cli('dupe.gpkg')
  self.assertEqual(r.returncode,3);self.assertIn('duplicate stable UUID',r.stderr);self.assertFalse(p.exists())
 def test_schema_and_crs_mismatch(self):
  create(self.r/'crs.gpkg',{1:row()},crs=4326)
  create(self.r/'schema.gpkg',{1:row()},fields=[('survey_uuid',ogr.OFTString),('status',ogr.OFTString)])
  for i,(m,msg) in enumerate([('crs.gpkg','geometry type or CRS differs'),('schema.gpkg','field names/types')]):
   r,p=self.cli(m,out=f'bad{i}.json');self.assertEqual(r.returncode,3,r.stderr);self.assertIn(msg,r.stderr);self.assertFalse(p.exists())
 def test_missing_layer_and_same_path(self):
  with self.assertRaisesRegex(AuditError,'requested exact layer'):audit(*self.args(master_layer='absent'),complete_scope=True)
  with self.assertRaisesRegex(AuditError,'distinct snapshot'):audit(*self.args('base.gpkg'),complete_scope=True)
 def test_no_mobile_edits_is_inconclusive(self):
  # Independent copy of baseline features with remapped FIDs and layer name.
  import shutil
  shutil.copyfile(self.r/'base.gpkg',self.r/'no-mobile.gpkg')
  shutil.copyfile(self.r/'base.gpkg',self.r/'same-master.gpkg')
  code,d=audit(self.r/'base.gpkg','survey',self.r/'no-mobile.gpkg','survey',self.r/'same-master.gpkg','survey','survey_uuid',complete_scope=True)
  self.assertEqual(code,4);self.assertEqual(d['status'],'NO_MOBILE_EDITS_OBSERVED')
 def test_empty_return_cannot_verify_mass_delete(self):
  create(self.r/'empty-mobile.gpkg',{},layer='survey_offline')
  create(self.r/'empty-master.gpkg',{})
  r,p=self.cli('empty-master.gpkg','empty-mobile.gpkg')
  self.assertEqual(r.returncode,4,r.stderr);self.assertEqual(json.loads(p.read_text())['status'],'INCONCLUSIVE_EMPTY_RETURN')
 def test_master_only_deletion_needs_review(self):
  from osgeo import ogr
  import shutil
  p=self.r/'master-missing.gpkg'
  shutil.copyfile(self.r/'master-clean.gpkg',p)
  ds=ogr.Open(str(p),1);layer=ds.GetLayerByName('survey')
  layer.SetAttributeFilter(f"survey_uuid = '{uid(13)}'")
  f=layer.GetNextFeature();layer.DeleteFeature(f.GetFID());ds=None
  r,p=self.cli('master-missing.gpkg')
  self.assertEqual(r.returncode,2,r.stderr);d=json.loads(p.read_text())
  self.assertEqual(d['counts'],{'reflected':11})
  self.assertTrue(any(x['kind']=='master_only_delete' and x['uuid']==uid(13) for x in d['master_only_context']))
 def test_packaged_extra_metadata_not_silent(self):
  import shutil
  p=self.r/'extra-mobile.gpkg'
  shutil.copyfile(self.r/'mobile.gpkg',p)
  ds=ogr.Open(str(p),1);layer=ds.GetLayerByName('survey_offline')
  layer.CreateField(ogr.FieldDefn('fid_1',ogr.OFTInteger64))
  ds=None
  r,p=self.cli('master-clean.gpkg','extra-mobile.gpkg',out='unignored.json')
  self.assertEqual(r.returncode,3);self.assertIn('compared field names/types',r.stderr);self.assertFalse(p.exists())
  r,p=self.cli('master-clean.gpkg','extra-mobile.gpkg',out='ignored.json',additional=('--ignore','fid_1'))
  self.assertEqual(r.returncode,0,r.stderr);d=json.loads(p.read_text())
  self.assertEqual(d['inputs'][1]['actually_ignored_attributes'],['fid_1'])
  self.assertEqual(d['counts'],{'reflected':11})
 def test_invalid_uuid_not_numeric_fallback(self):
  p=self.r/'bad-uuid.gpkg';create(p,{1:row()})
  ds=ogr.Open(str(p),1);layer=ds.GetLayerByName('survey')
  f=layer.GetNextFeature();f.SetField('survey_uuid','1');layer.SetFeature(f);ds=None
  r,p=self.cli('bad-uuid.gpkg');self.assertEqual(r.returncode,3);self.assertIn('invalid stable UUID',r.stderr);self.assertFalse(p.exists())
 def test_unknown_ignore_is_rejected(self):
  r,p=self.cli(additional=('--ignore','absent'))
  self.assertEqual(r.returncode,3,r.stderr);self.assertIn('Ignored attribute not found',r.stderr);self.assertFalse(p.exists())
 def test_unasserted_complete_scope_rejected(self):
  r,p=self.cli(complete_scope=False)
  self.assertEqual(r.returncode,3);self.assertIn('Complete identical layer scope must be asserted',r.stderr);self.assertFalse(p.exists())
 def test_snapshot_sidecars(self):
  (self.r/'master-faulted.gpkg-wal').write_bytes(b'fake')
  r,p=self.cli();self.assertEqual(r.returncode,3);self.assertIn('SQLite sidecar present',r.stderr);self.assertFalse(p.exists())
 def test_no_overwrite(self):
  p=Path(self.tmp.name)/'receipt.json';p.write_text('retain')
  r,_=self.cli();self.assertEqual(r.returncode,3);self.assertEqual(p.read_text(),'retain')
if __name__=='__main__':unittest.main(verbosity=2)
