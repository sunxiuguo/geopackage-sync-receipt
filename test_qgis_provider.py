"""Optional QGIS-native read-back of generated snapshots (no GUI workflow claim)."""
from pathlib import Path
from tempfile import TemporaryDirectory
from fixture import generate,uid
from gpkgverify import audit,digest
from qgis.core import QgsApplication,QgsProject,QgsVectorLayer,Qgis
import json,os

def main():
 with TemporaryDirectory() as d:
  root=Path(d);fixtures=generate(root/'fixture')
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
    ids[name]={f['survey_uuid']:f.id() for f in v.getFeatures()}
   # Actual native feature IDs are unrelated across the three layer copies.
   assert len({ids[x][uid(1)] for x in ('base','mobile','master-faulted')})==3
   assert uid(8) in ids['mobile'] and uid(8) not in ids['master-faulted']
   assert uid(4) in ids['base'] and uid(4) not in ids['mobile']
   code,report=audit(*[part for p,l in paths for part in (p,l)],'survey_uuid',complete_scope=True)
   assert code==2 and report['counts']['not_reflected']==2
   assert before==[digest(p) for p,_ in paths]
   print(json.dumps({'qgis':Qgis.QGIS_VERSION,'native_layer_counts':{n:len(v) for n,v in ids.items()},
                     'fixture_hashes_unchanged':True,'report_status':report['status'],'counts':report['counts']}))
   project.clear()
  finally:
   app.exitQgis()
if __name__=='__main__':main()
