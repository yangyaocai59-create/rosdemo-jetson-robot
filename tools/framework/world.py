"""Explicit distinction between selected map, measured pose, departure and history."""
import hashlib,json,time,math,re
from pathlib import Path
from framework.sensor_health import project as sensor_health
from framework.power_status import assess as assess_power
from framework.live_telemetry import project as project_task_live
from framework.tf_policy import max_age as max_tf_age
from framework.map_bundle import digest_from_files,MapBundleError

def obj(value):return value if isinstance(value,dict) else {}
def number(value):
 try:return type(value) in (int,float) and math.isfinite(value)
 except OverflowError:return False
def json_safe(value):
 """Make observational data JSON-safe; never turn a bad value into evidence."""
 if isinstance(value,dict):return {str(k):json_safe(v) for k,v in value.items()}
 if isinstance(value,(list,tuple)):return [json_safe(v) for v in value]
 if isinstance(value,float) and not math.isfinite(value):return None
 if value is None or isinstance(value,(str,int,float,bool)):return value
 return None

def sha256(value):return isinstance(value,str) and re.fullmatch(r'[0-9a-f]{64}',value) is not None

def manifest_revision(files):
 """Identify a selected *manifest*, not the loaded map or actual disk bytes.

 Both YAML and image must be present: a changed origin/resolution is a new
 manifest revision even when the PGM is identical. Optional SLAM artifacts,
 when recorded, also participate. Malformed entries fail closed. This token
 is informational and must not be used as a motion authorization.
 """
 if not isinstance(files,dict):return None
 extensions=('.yaml','.pgm','.posegraph','.data')
 items=[]
 for ext in extensions:
  if ext not in files:
   if ext in ('.yaml','.pgm'):return None
   continue
  entry=files[ext]
  if not isinstance(entry,dict) or not sha256(entry.get('sha256')):return None
  items.append([ext,entry['sha256']])
 digest=hashlib.sha256(json.dumps(items,separators=(',',':'),ensure_ascii=True).encode('ascii')).hexdigest()
 return {'algorithm':'sha256_manifest_artifacts_v1','digest':digest,'artifacts':[ext for ext,_ in items],
         'source':'selected_manifest_declared_hashes','on_disk_contents_verified':False,
         'live_localization_map_verified':False,'usable_for_motion_authorization':False}

def task_departure(current,result):
 """Project a result pose as history, never as proof of current position."""
 task_id=current.get('id');result_task_id=result.get('task_id')
 if result_task_id is not None and (not isinstance(task_id,str) or result_task_id!=task_id):return None,None
 for pose,source in ((result.get('home'),'home'),(obj(result.get('mapping_result')).get('start_pose'),'mapping_result.start_pose')):
  if isinstance(pose,(list,tuple)) and len(pose)==3 and all(number(x) for x in pose):
   return list(pose),{'field':source,'task_id':task_id if isinstance(task_id,str) else None,
                      'task_identity_bound':isinstance(task_id,str) and result_task_id==task_id,
                      'frame':'map_assumed_by_executor','current_position_verified':False,
                      'map_revision_bound':False,'usable_for_motion_authorization':False}
 return None,None

def read_object(path):
 try:
  value=json_safe(json.loads(Path(path).read_text()));return value if isinstance(value,dict) else {}
 except (OSError,ValueError):return {}

def mapping_start_reference(home,env,files):
 """Historical map-start metadata, not a confirmed doorway or live pose."""
 pose=home.get('pose');prefix=home.get('map_prefix');fingerprint=home.get('map_sha256')
 if (home.get('frame_id')!='map' or home.get('name')!='mapping_start_region'
     or not isinstance(pose,(list,tuple)) or len(pose)!=3 or not all(number(x) for x in pose)):
  return None
 selected_prefix=env.get('map_prefix');selected_hash=obj(files.get('.pgm')).get('sha256')
 identity_valid=(isinstance(prefix,str) and bool(prefix.strip()) and sha256(fingerprint)
                 and isinstance(selected_prefix,str) and bool(selected_prefix.strip()) and sha256(selected_hash))
 matches=(prefix==selected_prefix and fingerprint==selected_hash) if identity_valid else None
 return {'pose':list(pose),'frame':'map','source':'home_json_mapping_start_region',
         'selected_manifest_pgm_matches':matches,'on_disk_contents_verified':False,
         'live_localization_map_verified':False,'confirmed_doorway':False,
         'usable_for_motion_authorization':False}

def snapshot(root,current=None,check=None):
 root=Path(root);check=obj(json_safe(check));current=obj(json_safe(current));selected={};pointer=root/'search_environments/active.txt'
 try:
  selected_path=pointer.read_text().strip()
  if selected_path:
   folder=Path(selected_path);env=read_object(folder/'environment.json');manifest=read_object(folder/'manifest.json');home=read_object(folder/'home.json')
   files=obj(manifest.get('files'))
   # The map coordinate frame has a conventional zero, but that is not the
   # occupancy image's YAML origin. This snapshot does not inspect or verify
   # the referenced YAML, so reporting [0,0,0] would manufacture an image
   # origin and could confuse downstream spatial consumers.
   selected={'map_prefix':env.get('map_prefix'),'map_files':files,'activity_bounds':env.get('rectangle'),'map_origin':None,
             'map_origin_evidence':{'status':'not_evaluated','reason':'occupancy_yaml_origin_not_verified',
                                    'usable_for_motion_authorization':False},
             # home.json describes a mapping start, not a user-confirmed door.
             'doorway_reference':None,'doorway_reference_status':'not_confirmed',
             'mapping_start_reference':mapping_start_reference(home,env,files),
             'initial_pose_estimate':manifest.get('initial_pose'),'manifest_revision':manifest_revision(files)}
 except OSError:pass
 now=time.time();stamp=check.get('checked_unix_s',0);fresh=number(stamp) and 0<=now-stamp<=5
 result=obj(current.get('result'))
 # A conflicting task result cannot supply any departure or observation
 # history to this task. Keep owner-less older results as explicitly unbound
 # legacy history; they are never proof of current position or coverage.
 result_owner=result.get('task_id');current_id=current.get('id')
 result_binding=('legacy_unbound' if result and result_owner is None else
                 'matched' if result and isinstance(current_id,str) and result_owner==current_id else
                 'mismatch' if result else 'unavailable')
 if result_binding=='mismatch':result={}
 pose=obj(check.get('pose'));pose_stamp=pose.get('observed_unix_s')
 pose_age=now-pose_stamp if number(pose_stamp) else None
 source_age=pose.get('source_age_s');total_age=(max(0.,source_age)+pose_age if number(source_age) and pose_age is not None and pose_age>=0 else None)
 pose_display_limit=max_tf_age({}) # No supervisor limit in this snapshot: use conservative legacy fallback.
 # A pose observed after the completed check cannot belong to that snapshot.
 # In particular, do not mix a newer pose with an older map identity receipt.
 pose_in_check=number(pose_stamp) and number(stamp) and pose_stamp<=stamp
 measured_pose=pose if (fresh and pose_in_check and pose.get('frame')=='map' and all(number(pose.get(k)) for k in ('x','y','yaw')) and number(source_age) and source_age>=-.1 and total_age is not None and total_age<=pose_display_limit) else None
 loaded=obj(check.get('loaded_map')) if fresh else {}
 selected_hash=obj(obj(selected.get('map_files')).get('.pgm')).get('sha256')
 selected_prefix=selected.get('map_prefix');loaded_prefix=loaded.get('prefix');loaded_hash=loaded.get('sha256');loaded_mode=loaded.get('mode')
 has_identity=(isinstance(selected_prefix,str) and bool(selected_prefix.strip()) and sha256(selected_hash) and isinstance(loaded_prefix,str) and bool(loaded_prefix.strip()) and sha256(loaded_hash))
 # A matching path and PGM are not a matching localization configuration
 # when SLAM is mapping (or its mode is absent).  Never infer the mode from
 # matching paths, the presence of a process, or a stale check.
 if not has_identity:identity_matches=None
 elif selected_prefix!=loaded_prefix or selected_hash!=loaded_hash:identity_matches=False
 elif not isinstance(loaded_mode,str) or not loaded_mode.strip():identity_matches=None
 else:identity_matches=loaded_mode=='localization'
 # Legacy observations only prove a prefix/PGM comparison. New preflight
 # observations include all four disk artifacts; neither proves loaded memory.
 full_bundle_compared=False;bundle_evidence={'status':'unavailable','source':'preflight_disk_artifact_snapshot','live_map_contents_verified':False}
 if 'disk_bundle' in loaded:
  try:
   selected_digest=digest_from_files(selected.get('map_files'))
   observed=obj(loaded.get('disk_bundle'))
   observed_digest=digest_from_files(observed.get('files'))
   if observed.get('source')!='disk_artifact_snapshot' or observed.get('digest')!=observed_digest:raise MapBundleError('invalid receipt')
   full_bundle_compared=True
   matches=selected_digest==observed_digest
   bundle_evidence.update(status='match' if matches else 'mismatch',selected_digest=selected_digest,observed_digest=observed_digest)
   if not matches:identity_matches=False
  except MapBundleError:
   if identity_matches is True:identity_matches=None
 identity_evidence={'status':('match' if identity_matches is True else 'mismatch' if identity_matches is False else 'unavailable'),
                    'comparison':'selected_manifest_vs_preflight_reported_prefix_pgm_sha256_and_localization_mode',
                    'reported_slam_mode':loaded_mode if isinstance(loaded_mode,str) and loaded_mode.strip() else None,
                    'pgm_hash_is_complete_map_version':False,'live_map_contents_verified':False,
                    'full_disk_bundle_compared':full_bundle_compared,'disk_bundle':bundle_evidence,
                    'localization_session_bound':False,'checked_unix_s':stamp if fresh else None}
 departure,departure_evidence=task_departure(current,result)
 return {'schema_version':1,'selected_environment':selected,'selected_is_not_proof_of_loaded_map':True,
         'observed_unix_s':now,'loaded_map':loaded or None,'map_identity_matches':identity_matches,'map_identity_evidence':identity_evidence,'measured_pose':measured_pose,'pose_age_s':round(pose_age,3) if pose_age is not None else None,'pose_source_age_s':source_age if number(source_age) else None,'pose_total_age_s':round(total_age,3) if total_age is not None else None,'pose_display_limit_s':pose_display_limit,'localization_quality':'not_evaluated','pose_available_is_not_accuracy_proof':True,
         'live_observation':check if fresh else None,'last_check_unix_s':stamp or None,'observation_stale':not fresh,'sensor_health':sensor_health(check,now),'task_live_telemetry':project_task_live(current,time.monotonic()),'power':assess_power(check.get('motor_bus'),now),
         'current_task':{'id':(current or {}).get('id'),'state':(current or {}).get('state'),'target':(current or {}).get('target'),'result_task_binding':result_binding,'return_pose':departure,'return_pose_source':'task_result' if departure is not None else 'not_available','return_pose_evidence':departure_evidence,'last_task_views':result.get('observation_summary'),'views_are_history_not_live':True},
         'historical_target_positions_used':False,'named_places_supported':True,'historical_object_memory_enabled':False,
         'note':'地图原点、常用门口与本轮出发点分别记录。定位初值不是实时位置；旧任务照片坐标不参与新搜索。'}
