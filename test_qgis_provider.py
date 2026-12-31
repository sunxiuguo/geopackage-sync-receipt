"""Optional QGIS-native read-back of generated snapshots (no GUI workflow claim)."""
from pathlib import Path
from tempfile import TemporaryDirectory
from fixture import generate,uid
from gpkgverify import audit,digest
from qgis.core import QgsApplication,QgsProject,QgsVectorLayer,QgsExpression,Qgis
from osgeo import ogr
from uuid import UUID
import json,os

def main():
 with TemporaryDirectory() as d:
  root=Path(d);fixtures=generate(root/'fixture')
  # Simulate UUID formats already present in a closed returned survey.
  ds=ogr.Open(str(fixtures/'mobile.gpkg'),1)
  native=ds.GetLayerByName('survey_offline')
  for feature in native:
   key=feature['survey_uuid']
   if key==uid(8):
    feature.SetField('survey_uuid','{'+key+'}')
    assert native.SetFeature(feature)==0
   if key==uid(9):
    feature.SetField('survey_uuid',UUID(key).hex)
    assert native.SetFeature(feature)==0
  feature=None;native=None;ds=None
  app=QgsApplication([],False,str(root/'profile'))
  app.initQgis()
  try:
   paths=[(fixtures/'base.gpkg','survey'),(fixtures/'mobile.gpkg','survey_offline'),(fixtures/'master-faulted.gpkg','survey')]
   before=[digest(p) for p,_ in paths]
   project=QgsProject.instance()
   for p,layer in paths:
    vl=QgsVectorLayer(f'{p}|layername={layer}',p.stem,'ogr')
    assert vl.isValid(),p
    assert vl.fields().indexFromName('survey_uuid')>=0
    project.addMapLayer(vl)
   project.setFileName(str(root/'survey.qgz'))
   assert project.write()
   project.clear()
   assert project.read(str(root/'survey.qgz'))
   layers={v.name():v for v in project.mapLayers().values()}
   ids={}
   for name,v in layers.items():
    assert v.isValid(),name
    ids[name]={str(UUID(f['survey_uuid'])):f.id() for f in v.getFeatures()}
   # Actual native feature IDs are unrelated across the three layer copies.
   assert len({ids[x][uid(1)] for x in ('base','mobile','master-faulted')})==3
   assert uid(8) in ids['mobile'] and uid(8) not in ids['master-faulted']
   assert uid(4) in ids['base'] and uid(4) not in ids['mobile']
   code,report=audit(*[part for p,l in paths for part in (p,l)],'survey_uuid',complete_scope=True)
   assert code==2 and report['counts']=={
       'divergent':2,'missing_master_feature':1,'not_reflected':2,'reflected':6}
   # Confirm the new field default really emits bare dashed text in this QGIS.
   generated=QgsExpression("uuid('WithoutBraces')").evaluate()
   assert str(UUID(generated))==generated
   braced=QgsExpression("uuid()").evaluate()
   assert braced.startswith("{") and braced.endswith("}") and str(UUID(braced))==braced[1:-1]
   returned=layers['mobile']; master=layers['master-faulted']
   # Regression: the original exact equality missed a correctly flagged insert.
   returned.selectByExpression(f'"survey_uuid" = \'{uid(8)}\'')
   assert returned.selectedFeatureCount()==0
   def lookup(key):
    return ("replace(replace(replace(lower(\"survey_uuid\"), '{', ''), '}', ''), '-', '')"
            f"\n= replace('{key}', '-', '')")
   for n in (7,8,9):
    returned.selectByExpression(lookup(uid(n)))
    assert returned.selectedFeatureCount()==1
    assert str(UUID(returned.selectedFeatures()[0]['survey_uuid']))==uid(n)
   master.selectByExpression(lookup(uid(8)))
   assert master.selectedFeatureCount()==0
   returned.removeSelection();master.removeSelection()
   # QGIS upper-case and compact formatting are compared read-only.
   alpha='abcdefab-cdef-abcd-efab-cdefabcdefab'
   assert QgsExpression("lower('"+alpha.upper()+"')").evaluate()==alpha

   assert before==[digest(p) for p,_ in paths]
   print(json.dumps({'qgis':Qgis.QGIS_VERSION,'native_layer_counts':{n:len(v) for n,v in ids.items()},
                     'uuid_lookup':{'old_braced':0,'returned_bare_braced_compact':[1,1,1],'master_missing_insert':0},'fixture_hashes_unchanged':True,'report_status':report['status'],'counts':report['counts']}))
   project.clear()
  finally:
   app.exitQgis()
if __name__=='__main__':main()
