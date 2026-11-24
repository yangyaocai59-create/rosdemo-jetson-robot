"""Actual publish completion and source age, no ROS or devices."""
from pathlib import Path
import sys
import threading
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'src/rosdemo_motion_guard'))
from rosdemo_motion_guard.node import PublicationJournal


def test_no_receipt_before_send_completes_and_slow_send_keeps_original_time():
    now=[10.];journal=PublicationJournal(clock=lambda:now[0]);entered=threading.Event();release=threading.Event()
    def send():entered.set();assert release.wait(2);now[0]=11.
    worker=threading.Thread(target=lambda:journal.publish([0.]*6,send));worker.start();assert entered.wait(1)
    try:
        assert journal.snapshot() is None
        with pytest.raises(RuntimeError):journal.publish([1.]*6,lambda:pytest.fail('concurrent send'))
    finally:release.set();worker.join(2)
    assert not worker.is_alive()
    receipt=journal.snapshot();assert receipt['generated_monotonic_s']==10.
    assert receipt['sequence']==1
    receipt['velocity'][0]=5
    assert journal.snapshot()['velocity']==[0.]*6


@pytest.mark.parametrize('bad',['send','clock','payload'])
def test_failed_publication_never_keeps_last_good_zero_receipt(bad):
    now=[10.];j=PublicationJournal(clock=lambda:now[0]);j.publish([0.]*6,lambda:None);now[0]+=1
    def send():
        if bad=='send':raise OSError('publication failed')
        if bad=='clock':now[0]=9.
    with pytest.raises((OSError,ValueError)):j.publish([False]*6 if bad=='payload' else [0.]*6,send)
    assert j.snapshot() is None
    with pytest.raises(RuntimeError):j.publish([0.]*6,lambda:pytest.fail('failure cannot auto recover'))


def test_full_velocity_and_distinct_sequence_recorded_without_refresh_on_read():
    now=[10.];j=PublicationJournal(clock=lambda:now[0]);j.publish([0.]*6,lambda:None)
    now[0]+=.02;j.publish([.1,0.,0.,0.,0.,.2],lambda:None)
    value=j.snapshot();now[0]+=1
    assert j.snapshot()==value and value['sequence']==2 and value['velocity'][-1]==.2
