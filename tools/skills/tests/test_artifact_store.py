import sys
from pathlib import Path
from dataclasses import dataclass
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from skills.artifact_store import TaskArtifactStore
from framework.authority_protocol import AuthorityError


@dataclass
class Evidence:
    task_id:str='task'
    target_class:str='bottle'
    first_stamp_ns:int=1
    second_stamp_ns:int=2
    detection:dict=None


def test_task_local_evidence_cannot_mutate_or_cross_tasks():
    store=TaskArtifactStore('task');e=Evidence(detection={'confidence':.4})
    ref=store.put_confirmation(e);e.detection['confidence']=.9
    read=store.get(ref,kind='confirmation',task_id='task')
    assert read.detection['confidence']==.4
    read.detection['confidence']=0
    assert store.get(ref,kind='confirmation',task_id='task').detection['confidence']==.4
    with pytest.raises(AuthorityError):store.get(ref,kind='confirmation',task_id='other')
    with pytest.raises(AuthorityError):store.put_confirmation(Evidence(task_id='other'))


def test_repeated_source_frame_is_not_confirmation_and_store_is_bounded():
    store=TaskArtifactStore('task',capacity=1)
    with pytest.raises(ValueError):store.put_confirmation(Evidence(first_stamp_ns=2,second_stamp_ns=2))
    store.put_confirmation(Evidence())
    with pytest.raises(AuthorityError):store.put_confirmation(Evidence())
