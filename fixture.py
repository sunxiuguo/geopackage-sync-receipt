"""Generate made-up survey observations using native GDAL GeoPackage writes."""
from osgeo import gdal,ogr,osr
from pathlib import Path
from uuid import UUID
import sys

def uid(n):return str(UUID(int=n))
def row(status='checked',note='original',xy=(1.,2.),reading=12.5):return (status,note,xy,reading)

def create(path,rows,*,layer='survey',crs=3857,fields=None,fid_offset=0,duplicate=None):
 gdal.UseExceptions()
 path=Path(path)
 if path.exists():raise FileExistsError(path)
 ds=ogr.GetDriverByName('GPKG').CreateDataSource(str(path))
 srs=osr.SpatialReference();srs.ImportFromEPSG(crs)
 lyr=ds.CreateLayer(layer,srs,ogr.wkbPoint)
 schema=fields or [('survey_uuid',ogr.OFTString),('status',ogr.OFTString),('note',ogr.OFTString),('reading',ogr.OFTReal)]
 for name,kind in schema:lyr.CreateField(ogr.FieldDefn(name,kind))
 items=list(rows.items())
 if duplicate is not None:items.append((duplicate,rows[duplicate]))
 for fid,(n,values) in enumerate(items,1+fid_offset):
  f=ogr.Feature(lyr.GetLayerDefn());f.SetFID(fid)
  status,note,xy,reading=values
  data={'survey_uuid':uid(n),'status':status,'note':note,'reading':reading}
  for name,value in data.items():
   if f.GetFieldIndex(name)!=-1 and value is not None:f.SetField(name,value)
  if xy is not None:
   geom=ogr.Geometry(ogr.wkbPoint);geom.AddPoint_2D(*xy);f.SetGeometry(geom)
  lyr.CreateFeature(f)
 ds=None

def generate(root):
 root=Path(root);root.mkdir()
 base={n:row(xy=(n*1.,n*2.)) for n in (1,2,3,4,5,6,11,12,13)}
 base[12]=row(xy=None,reading=None)
 mobile=dict(base)
 mobile[1]=row('updated',xy=(1.,2.))
 mobile[2]=row('updated',xy=(2.,4.))
 mobile[3]=row(xy=(30.,60.))
 del mobile[4],mobile[5]
 mobile[7]=row('new',xy=(7.,14.));mobile[8]=row('new',xy=(8.,16.));mobile[9]=row('new',xy=(9.,18.))
 mobile[11]=row(xy=(111.,222.))
 mobile[12]=row(xy=(12.,24.),reading=22.5)
 master=dict(base)
 master[1]=row('updated','desk change',(1.,2.))
 del master[3],master[4]
 master[5]=row(note='desk conflict',xy=(5.,10.))
 master[7]=mobile[7];master[9]=row('other',xy=(9.,18.))
 master[10]=row('master-only',xy=(10.,20.))
 master[11]=mobile[11]
 master[12]=mobile[12]
 master[13]=row(note='desk-only',xy=(13.,26.))
 clean=dict(mobile);clean[1]=master[1];clean[10]=master[10];clean[13]=master[13]
 create(root/'base.gpkg',base)
 create(root/'mobile.gpkg',mobile,layer='survey_offline',fid_offset=100)
 create(root/'master-faulted.gpkg',master,fid_offset=200)
 create(root/'master-clean.gpkg',clean,fid_offset=300)
 return root
if __name__=='__main__':generate(sys.argv[1])
