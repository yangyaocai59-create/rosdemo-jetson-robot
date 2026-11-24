"""Offline skill contract; all navigation, wheels and writer I/O are fakes."""
import sys
from pathlib import Path
from types import SimpleNamespace as S

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from skills.visual_evidence import VisualEvidenceSkill


class Fixture:
    def __init__(self):
        self.events = []
        self.time = 0.
        self.frame = S(stamp_ns=20)
        self.evidence = S(task_id='task-a', target_class='bottle',
                          first_stamp_ns=10, second_stamp_ns=20,
                          first_detection={'label':'bottle'}, second_detection={'label':'bottle'})
        self.job = S(process=S(pid=123), start=lambda:self.events.append('start'),
                     done=lambda:True, ensure_cleanup=lambda:self.events.append('cleanup'),
                     enforce_timeout=lambda:False, result=lambda:{'saved':'photo','source_stamp_ns':20})
        self.attached = None
        self.skill = VisualEvidenceSkill(
            task_id='task-a', target='bottle',
            cache=S(get_pinned=lambda stamps:self.frame if self.frame.stamp_ns in stamps else None,
                    release=lambda:self.events.append('release')),
            check_navigation_idle=lambda:self.events.append('nav_idle'),
            stop_and_verify=lambda:self.events.append('wheels_verified'),
            guard=lambda:self.events.append('guard'), spin=self.spin,
            position=lambda evidence,frame:(None,'depth_unavailable'),
            make_job=self.make_job, attach_job=self.attach,
            terminate_job=lambda job:self.events.append('terminated'),
            record=lambda name,data:self.events.append(name),
            timeout_error=lambda:TimeoutError('writer timeout'), clock=lambda:self.time)

    def make_job(self, evidence, frame, mapped, reason):
        self.events.append('make_job')
        self.saved_evidence = evidence
        self.saved_frame = frame
        assert mapped is None and reason == 'depth_unavailable'
        return self.job

    def attach(self, job):
        self.attached = job
        self.events.append('attach' if job is not None else 'detach')

    def spin(self, seconds):
        self.time += seconds


def fail(message):
    raise RuntimeError(message)


def test_success_is_one_attempt_with_exact_pinned_frame_not_new_observation():
    f=Fixture()
    result=f.skill.run(f.evidence)
    assert result.photo['source_stamp_ns']==20 and result.warning is None
    assert f.saved_evidence is not f.evidence
    assert f.saved_frame is f.frame
    assert f.events.index('wheels_verified') < f.events.index('start')
    assert f.events.index('cleanup') < f.events.index('detach') < f.events.index('photo_saved')
    assert f.attached is None
    previous=list(f.events)
    with pytest.raises(RuntimeError,match='already consumed'):f.skill.run(f.evidence)
    assert f.events==previous  # no second cleanup/release while another attempt may run


@pytest.mark.parametrize('field,value',[('task_id','old-task'),('target_class','apple')])
def test_cross_task_or_target_rejected_before_any_device_callback(field,value):
    f=Fixture();setattr(f.evidence,field,value)
    with pytest.raises(ValueError,match='mismatch'):f.skill.run(f.evidence)
    assert f.events==['release']


@pytest.mark.parametrize('callback',['check_navigation_idle','stop_and_verify','guard'])
def test_safety_or_navigation_unknown_never_writes(callback):
    f=Fixture();setattr(f.skill,callback,lambda:fail('unknown'))
    with pytest.raises(RuntimeError,match='unknown'):f.skill.run(f.evidence)
    assert 'start' not in f.events and f.events[-1]=='release'


def test_fallback_uses_only_first_pinned_confirmation_image():
    f=Fixture();f.frame.stamp_ns=10
    f.job.result=lambda:{'saved':'first-photo','source_stamp_ns':10}
    result=f.skill.run(f.evidence)
    assert f.time>=1.0 and result.photo['source_stamp_ns']==10
    assert f.saved_frame.stamp_ns==10


def test_confirmation_is_frozen_before_spinning_for_late_frame():
    f=Fixture();f.frame.stamp_ns=10
    def spin(seconds):
        f.spin(seconds)
        f.evidence.first_detection['label']='apple'
        f.evidence.second_stamp_ns=999
    f.skill.spin=spin
    f.skill.run(f.evidence)
    assert f.saved_evidence.first_detection['label']=='bottle'
    assert f.saved_evidence.second_stamp_ns==20


def test_start_failure_cleans_owned_job_before_returnable_warning():
    f=Fixture();f.job.start=lambda:fail('startup failure')
    result=f.skill.run(f.evidence)
    assert result.photo is None and 'startup failure' in result.warning
    assert f.events.index('terminated') < f.events.index('detach') < f.events.index('photo_save_failed')
    assert f.attached is None


def test_failed_start_cleanup_keeps_job_for_outer_stop_path():
    f=Fixture();f.job.start=lambda:fail('startup failure')
    f.skill.terminate_job=lambda job:fail('unconfirmed cleanup')
    with pytest.raises(RuntimeError,match='unconfirmed cleanup'):f.skill.run(f.evidence)
    assert f.attached is f.job and 'photo_save_failed' not in f.events


def test_safety_change_after_worker_finishes_rejects_result_and_keeps_job():
    f=Fixture()
    def guard():
        if 'cleanup' in f.events:fail('gate stopped task')
    f.skill.guard=guard
    f.job.result=lambda:pytest.fail('must not claim result')
    with pytest.raises(RuntimeError,match='gate stopped task'):f.skill.run(f.evidence)
    assert f.attached is f.job and 'photo_saved' not in f.events


def test_reentrant_attempt_cannot_release_original_pin_or_start_second_job():
    f=Fixture()
    def start():
        with pytest.raises(RuntimeError,match='already consumed'):f.skill.run(f.evidence)
        assert 'release' not in f.events
    f.job.start=start
    f.skill.run(f.evidence)
    assert f.events.count('make_job')==1 and f.events.count('release')==1
