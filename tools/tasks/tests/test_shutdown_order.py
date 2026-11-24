import sys
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import shutdown_task_and_speech


def test_motion_cancel_is_requested_before_waiting_for_audio_cleanup():
 calls=[]
 class Speech:
  def request_stop(self):calls.append('request_speech_stop')
  def close(self):calls.append('wait_speech_cleanup')
 class Manager:
  def shutdown(self):calls.append('cancel_task')
 shutdown_task_and_speech(Manager(),Speech())
 assert calls==['request_speech_stop','cancel_task','wait_speech_cleanup']


def test_audio_cleanup_still_occurs_when_manager_shutdown_fails():
 calls=[]
 class Speech:
  def request_stop(self):calls.append('request_speech_stop')
  def close(self):calls.append('wait_speech_cleanup')
 class Manager:
  def shutdown(self):calls.append('cancel_task');raise RuntimeError('manager failure')
 with pytest.raises(RuntimeError):shutdown_task_and_speech(Manager(),Speech())
 assert calls==['request_speech_stop','cancel_task','wait_speech_cleanup']


def test_recording_cancel_requested_before_waiting_for_task_and_audio():
 calls=[]
 class Speech:
  def request_stop(self):calls.append('request_speech_stop')
  def close(self):calls.append('wait_speech_cleanup')
 class Voice:
  def request_stop(self):calls.append('request_recording_stop')
  def close(self):calls.append('wait_recording_cleanup')
 class Manager:
  def shutdown(self):calls.append('cancel_task')
 shutdown_task_and_speech(Manager(),Speech(),Voice())
 assert calls==['request_speech_stop','request_recording_stop','cancel_task','wait_recording_cleanup','wait_speech_cleanup']


def test_speech_cleanup_runs_even_if_recording_cleanup_fails():
 calls=[]
 class Speech:
  def request_stop(self):pass
  def close(self):calls.append('speech_closed')
 class Voice:
  def request_stop(self):pass
  def close(self):raise RuntimeError('recording cleanup error')
 class Manager:
  def shutdown(self):calls.append('cancel_task')
 with pytest.raises(RuntimeError):shutdown_task_and_speech(Manager(),Speech(),Voice())
 assert calls==['cancel_task','speech_closed']
