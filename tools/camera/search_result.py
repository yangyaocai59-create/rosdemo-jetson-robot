"""Human-readable search outcomes; reporting only, never an input to planning."""
import argparse,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from framework.result_contract import normalize,capture_confirmation,cleanup_incomplete,photo_saved_fact

def describe(r):
    error=r.get('error') or ''
    perception=r.get('perception_result') if isinstance(r.get('perception_result'),dict) else {}
    photo=r.get('photo') if isinstance(r.get('photo'),dict) else {}
    saved=photo_saved_fact(r) is True
    if r.get('stopped_verified') is not True:
        code,text='stop_unverified','未能确认四轮停止，请现场确认停车'
    elif cleanup_incomplete(r):
        code,text='handoff_unconfirmed','停车反馈已确认，但控制权交接未确认；请核对任务和现场状态'
    elif error:
        failure=normalize(r,'find_object')['failure']
        if failure['source']=='typed_executor_error':
            code={'VISION_UNAVAILABLE':'camera_unavailable','CAPTURE_FAILED':'capture_failed',
                  'RETURN_FAILED':'return_failed','SAFETY_GATE':'safety_stop',
                  'BASE_FAULT':'base_fault','CANCEL_FAILED':'cancel_failed',
                  'LOCALIZATION_OR_MAP':'localization_failed','NAVIGATION_FAILED':'navigation_failed'}.get(failure['code'],'failed')
            text=failure['message']
        elif 'Operator interrupted' in error:code,text='interrupted','任务已中止并停车'
        elif 'camera' in error.lower():code,text='camera_unavailable','新鲜识别数据中断或不可用，已保护停车'
        elif 'Not at fixed doorway' in error or 'Return pose outside tolerance' in error:code,text='return_pose_unverified','已停车，但返航位置/朝向校验未通过；查看原始误差'
        elif r.get('phase')=='return':code,text='return_failed','返航未完成，已停车；需检查定位、障碍和导航日志'
        elif 'Capture' in error or 'Photo' in error:code,text='capture_failed','拍照或照片坐标校验失败，已停车'
        elif 'supervisor' in error.lower():code,text='safety_stop','独立安全门控停止任务'
        else:code,text='failed','任务异常停止，详见原始错误'
    elif r.get('returned') is not True:code,text='incomplete','任务未完成返航'
    elif r.get('operation')=='return_home':code,text='returned','已返回原任务出发点并停车'
    elif perception.get('target_confirmed') is True and not saved:code,text='capture_failed','已识别目标，但照片未确认保存；已返航停车'
    elif r.get('capture_warning') or (saved and capture_confirmation(r) is not True):code,text='capture_unconfirmed_returned','照片、目标或坐标未完全确认，已返航停车；查看拍照诊断'
    elif saved:
        code,text='success','已找到目标、保存照片并返航停车'
        if photo.get('capture_mode')=='visual_evidence' and perception.get('map_position_confirmed') is False:
            text+='；目标地图坐标不可用'
    else:code,text='not_found','本轮未确认目标，已返航停车；不代表地图内没有目标'
    return {'code':code,'message':text}

def render(r,directory):
    outcome=describe(r)
    photo=(r.get('photo') or {}).get('saved') if photo_saved_fact(r) is True else None
    return '\n'.join([outcome['message'],f"结果：{directory / 'result.json'}",
        f"照片：{photo or '本轮没有确认照片'}",f"返航：{'已完成' if r.get('returned') is True else '未完成'}",
        f"停车：{'四轮停止已确认' if r.get('stopped_verified') is True else '尚未确认'}",
        f"原始错误：{r.get('error') or '无'}"])

def main():
    p=argparse.ArgumentParser();p.add_argument('directory',nargs='?',type=Path);a=p.parse_args()
    directory=a.directory
    if directory is None:
        root=Path.home()/'rosdemo_photos'
        candidates=[d for pattern in ('search_*','find_bottle_*') for d in root.glob(pattern) if d.is_dir()]
        if not candidates:raise SystemExit('尚无搜索任务记录')
        directory=max(candidates,key=lambda d:d.stat().st_mtime)
    path=directory/'result.json'
    if not path.exists():raise SystemExit(f'此任务尚无最终结果，可能仍运行或未正常退出：{directory}；不能视为成功')
    print(render(json.loads(path.read_text()),directory))
if __name__=='__main__':main()
