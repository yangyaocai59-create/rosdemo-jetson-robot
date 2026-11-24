import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from framework.diagnostic_report import build_report,MAX_REPORT_BYTES,MAX_EVENTS,MAX_REQUESTS


def test_report_retains_known_facts_without_raw_content():
    secret='TOP_SECRET_BEARER_VALUE'
    task_id='a'*32
    report=build_report(
        runtime={'mode':'search','state':'services_started','error':secret,
                 'components':{'stack':{'running':True,'log':secret}},'external_processes':[]},
        system={'memory_available_mib':1500,'temperature_c':{secret:50}},
        sensor_health={'check_recent':True,'streams':{'scan':{'receipt_state':'recent',
                         'receive_age_s':.1,'diagnostic':{'Authorization':secret}}}},
        current_task={'id':task_id,'task':'find_object','state':'finished','message':secret,
                      'result':{'stopped_verified':True,'returned':False,
                                'failure':{'code':'BASE_FAULT','raw_error':secret}}},
        events=[{'sequence':1,'task_id':task_id,'code':'base_fault','text':secret}],
        last_check={'task':'find_object','ready':False,'issues':[secret,'雷达数据未更新：检查USB和雷达驱动'],
                    'tf_diagnostic':{'detail':secret}},
        service_timing={'requests':[{'id':task_id,'method':'GET','route':secret,
                                    'headers':{'Authorization':secret}}]},created_unix_s=100)
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False)
    assert secret not in raw
    assert report['current_task']['failure_code']=='BASE_FAULT'
    assert report['current_task']['stopped_verified'] is True
    assert report['current_task']['returned'] is False
    assert report['last_check']['issues_count']==2
    assert report['last_check']['issue_codes']==['SCAN_NOT_FRESH']
    assert report['last_check']['tf_error_present'] is True
    assert report['service_timing']['requests'][0]['route'] is None
    assert report['motion_submitted'] is False


def test_counts_sizes_and_unknown_states_are_bounded_and_fail_closed():
    huge='SECRET'*1_000_000
    entries=[{'sequence':i,'task_id':'a'*32,'code':'progress','text':huge} for i in range(1000)]
    requests=[{'id':'b'*32,'method':'GET','route':'/api/v1/status','body':huge} for _ in range(1000)]
    report=build_report(runtime={'mode':huge,'state':huge},system={'memory_available_mib':float('inf')},
        sensor_health={},current_task={'state':huge,'result':{'stopped_verified':'yes'}},events=entries,
        last_check={},service_timing={'requests':requests},created_unix_s=100)
    raw=json.dumps(report,ensure_ascii=False,allow_nan=False).encode()
    assert len(raw)<=MAX_REPORT_BYTES
    assert len(report['events'])<=MAX_EVENTS
    assert len(report['service_timing']['requests'])<=MAX_REQUESTS
    assert b'SECRET' not in raw
    assert report['runtime']['state'] is None
    assert report['current_task']['stopped_verified'] is None
    assert report['system']['memory_available_mib'] is None


def test_malformed_nested_inputs_cannot_synthesize_stop_or_readiness():
    report=build_report(runtime=None,system=None,sensor_health=None,current_task='bad',
                        events=[None,123],last_check={'ready':'yes'},
                        service_timing={'requests':[None,3]},created_unix_s=float('nan'))
    assert report['created_unix_s'] is None
    assert report['current_task'] is None
    assert report['last_check']['ready'] is None
    assert report['events']==[]
    assert report['service_timing']['requests']==[]


def test_maintenance_and_projected_terminal_event_survive_privacy_filter():
    secret='do-not-export-private-state'
    report=build_report(runtime={'maintenance_required':True,'error':secret},system={},sensor_health={},
        current_task={'id':'a'*32,'state':'interrupted','terminal_record_unconfirmed':True,
                      'result':None,'message':secret},
        events=[{'sequence':1,'task_id':'a'*32,'code':'terminal_unconfirmed','text':secret}],
        last_check={},service_timing={'requests':[{'method':'POST','route':'/api/v1/requests/revoke'}]})
    assert report['runtime']['maintenance_required'] is True
    assert report['current_task']['terminal_record_unconfirmed'] is True
    assert report['current_task']['stopped_verified'] is None
    assert report['events'][0]['code']=='terminal_unconfirmed'
    assert report['service_timing']['requests'][0]['route']=='/api/v1/requests/revoke'
    assert secret not in json.dumps(report,ensure_ascii=False)
