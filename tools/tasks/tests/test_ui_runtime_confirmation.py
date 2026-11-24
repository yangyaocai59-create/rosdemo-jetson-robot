"""Execute real UI handlers with fake DOM/API; never connect to robot services."""
from pathlib import Path
import shutil
import subprocess

import pytest

SOURCE = (Path(__file__).resolve().parents[1] / 'task.js').read_text()


def line(prefix):
    return next(row for row in SOURCE.splitlines() if row.startswith(prefix))


COMMON = r'''
const elements={};const $=id=>elements[id]||(elements[id]={checked:false,disabled:false,value:'',textContent:'',click(){throw Error('unexpected click');}});
function assert(ok,msg){if(!ok)throw Error(msg);}
let confirmationGeneration=0,voiceIntent=null,runtimeObservation=null,runtimeSerial=0,runtimeObservedAt=null;let now=1000;const performance={now:()=>now};
let pending=false,current=null,voiceTime=now,voiceTaskId=null,requestId=null;
function buttons(){};function serviceVersionText(){return '';}
async function refresh(){};let api=async()=>{};function confirm(){return true;}
function statusFresh(){return true;}function showTiming(){};function showSensorHealth(){};
function arm(){ $('ready').checked=true;voiceIntent={action:'find_bottle'};$('voiceConfirm').disabled=false; }
function invalid(){assert(!$('ready').checked&&voiceIntent===null&&$('voiceConfirm').disabled,'old confirmation survived');}
function snapshot(pid=123){return {mode:'search',state:'services_started',components:{stack:{pid,started_unix_s:100,running:true}},external_processes:[],note:'processes only'};}
''' + '\n'.join(line(prefix) for prefix in (
    'function invalidateConfirmation(', 'function voiceIntentFresh(', 'function runtimeFresh(', 'function runtimeObservationKey(',
    'function observeRuntime(', 'function forgetRuntime(',
    'async function runtimeRefresh(',
))


def run_js(tmp_path, body, handlers=()):
    gjs = shutil.which('gjs')
    if not gjs:
        pytest.skip('gjs unavailable')
    script = COMMON + '\n' + '\n'.join(line(h) for h in handlers)
    script += '\n(async()=>{\n' + body + "\nprint('OK');})().catch(e=>{printerr(e.stack);imports.system.exit(1);});"
    path = tmp_path / 'runtime_ui.js'
    path.write_text(script)
    result = subprocess.run([gjs, str(path)], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
    assert 'OK' in result.stdout


def test_only_changed_runtime_identity_invalidates(tmp_path):
    run_js(tmp_path, r'''
let d=snapshot();d.components.vision={pid:124,started_unix_s:101,running:true};
arm();observeRuntime(d);invalid();arm();
observeRuntime({...d,components:{vision:d.components.vision,stack:d.components.stack},note:'new message',readiness:{checked_at:99}});
assert($('ready').checked&&voiceIntent,'ordinary poll erased confirmation');
for(const edit of [x=>x.components.stack.pid++,x=>x.components.stack.started_unix_s++,x=>x.components.stack.running=false,x=>x.mode='localization',x=>x.state='starting',x=>x.external_processes.push({name:'keyboard',pid:999})]){
 const changed=JSON.parse(JSON.stringify(d));observeRuntime(d);arm();edit(changed);observeRuntime(changed);invalid();
}
''')


@pytest.mark.parametrize('reply', ['null', "{...snapshot(),components:{stack:{pid:123,running:true}}}", "{...snapshot(),external_processes:[null]}", "{...snapshot(),external_processes:[{name:'keyboard',pid:0}]}", "new Error('timeout')"])
def test_failed_or_malformed_runtime_discards_confirmation(tmp_path, reply):
    run_js(tmp_path, f'''
observeRuntime(snapshot());arm();api=async()=>{{const d={reply};if(d instanceof Error)throw d;return d;}};
await runtimeRefresh();invalid();assert(runtimeObservation===null,'failed state kept identity');
''')


@pytest.mark.parametrize('late_failure', [False, True])
def test_late_runtime_response_cannot_replace_newer_observation(tmp_path, late_failure):
    outcome = "rejectOld(Error('old timeout'))" if late_failure else 'resolveOld(snapshot(55))'
    run_js(tmp_path, f'''
let resolveOld,rejectOld;api=()=>new Promise((yes,no)=>{{resolveOld=yes;rejectOld=no;}});
const old=runtimeRefresh();api=async()=>snapshot(222);await runtimeRefresh();arm();
const key=runtimeObservation,text=$('runtimeStatus').textContent;
{outcome};await old;
assert(runtimeObservation===key&&$('runtimeStatus').textContent===text,'late response replaced newer state');
assert($('ready').checked&&voiceIntent,'late response invalidated fresh confirmation');
''')


@pytest.mark.parametrize('handler,path', [('switchMode','runtime/mode'),('useMap','environment/use-completed-map'),('selectMap','environment/select-map')])
def test_changes_invalidate_before_request_even_when_request_fails(tmp_path, handler, path):
    run_js(tmp_path, f'''
current={{id:'map-task'}};for(const id of ['poseX','poseY','poseYaw'])$(id).value='0';$('poseConfirmed').checked=true;
arm();let sent=false;api=async p=>{{if(p==='{path}'){{invalid();sent=true;throw Error('reply lost');}}return snapshot();}};
await $('{handler}').onclick();assert(sent,'change not requested');invalid();
''', (f"$('{handler}').onclick=",))


@pytest.mark.parametrize('action', ['map_room', 'find_object'])
def test_voice_does_not_submit_retained_intent_after_confirmation_changed(tmp_path, action):
    run_js(tmp_path, f'''
arm();voiceIntent={{action:'{action}',target:'bottle'}};
refresh=async()=>{{invalidateConfirmation();$('ready').checked=true;$('mapstart').disabled=false;$('start').disabled=false;}};
await $('voiceConfirm').onclick();assert($('error').textContent,'no rejection explained');
''', ("$('voiceConfirm').onclick=",))


@pytest.mark.parametrize('handler', ['check', 'modeCheck'])
def test_failed_readiness_invalidates_existing_confirmation(tmp_path, handler):
    run_js(tmp_path, f'''
arm();api=async p=>p==='runtime'?snapshot():{{ready:false,issues:['scan stale']}};
await $('{handler}').onclick();invalid();
''', (f"$('{handler}').onclick=",))


def test_parameter_changes_discard_old_voice_and_field_confirmation(tmp_path):
    run_js(tmp_path, r'''
for(const id of ['target','mapmode','forward','left','right','runtimeMode']){arm();$(id).onchange();invalid();}
''', ("$('target').onchange=", "for(const id of ['mapmode'"))


def test_runtime_age_is_not_equated_with_robot_readiness(tmp_path):
    run_js(tmp_path, r'''
assert(!runtimeFresh(),'missing runtime accepted');observeRuntime(snapshot());assert(runtimeFresh(),'fresh process observation rejected');
now+=10000;assert(!runtimeFresh(),'stale runtime accepted');forgetRuntime();invalid();
observeRuntime(snapshot());now-=1;assert(!runtimeFresh(),'clock regression accepted');
''')


@pytest.mark.parametrize('action', ['map_room', 'find_object'])
@pytest.mark.parametrize('elapsed_ms', [30000, -1])
def test_voice_confirmation_rechecks_expiry_after_await(tmp_path, action, elapsed_ms):
    run_js(tmp_path, f'''
arm();voiceIntent={{action:'{action}',target:'bottle'}};
refresh=async()=>{{now+={elapsed_ms};$('mapstart').disabled=false;$('start').disabled=false;}};
await $('voiceConfirm').onclick();assert($('error').textContent,'expired voice dispatched');
''', ("$('voiceConfirm').onclick=",))


def test_same_process_after_suspended_tab_does_not_restore_old_confirmation(tmp_path):
    run_js(tmp_path, r'''
observeRuntime(snapshot());arm();now+=10001;
observeRuntime(snapshot());invalid();assert(runtimeFresh(),'new runtime receipt missing');
''')
