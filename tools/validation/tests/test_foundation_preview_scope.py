import ast
import importlib.util
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[3]
NODE=ROOT/'src/rosdemo_motion_guard/rosdemo_motion_guard/node.py'
spec=importlib.util.spec_from_file_location('foundation_preview_node',NODE)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


@pytest.mark.parametrize('topic',['/cmd_vel','/navigation/cmd_vel','cmd_vel','~/cmd_vel','/test/foundation/'])
def test_preview_rejects_real_or_ambiguous_output_names(topic):
    with pytest.raises(ValueError):module.validate_output(topic)


def test_parameter_and_resolved_ros_name_checked_before_publisher_creation():
    source=NODE.read_text()
    tree=ast.parse(source)
    # Both entry points pass their explicit output policy into the shared
    # constructor. Check the call and its order without depending on spacing
    # or the spelling of optional keyword arguments.
    calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call)]
    validations=[n for n in calls if isinstance(n.func,ast.Name) and n.func.id=='validate_output'
                 and n.args and isinstance(n.args[0],ast.Call)
                 and isinstance(n.args[0].func,ast.Attribute) and n.args[0].func.attr=='resolve_topic_name']
    publishers=[n for n in calls if isinstance(n.func,ast.Attribute) and n.func.attr=='create_publisher'
                and n.args and isinstance(n.args[0],ast.Name) and n.args[0].id=='Twist']
    assert len(validations)==len(publishers)==1
    assert validations[0].lineno<publishers[0].lineno
    assert any(k.arg=='controlled' and isinstance(k.value,ast.Name) and k.value.id=='controlled'
               for k in validations[0].keywords)
    # Importing the package must not initialize ROS or start IO.
    assert not any(isinstance(n,ast.Import) and any(x.name=='rclpy' for x in n.names) for n in tree.body)
