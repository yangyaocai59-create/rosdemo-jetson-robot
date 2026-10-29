import sys,math
from pathlib import Path
import numpy as np
import pytest,yaml
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from rosdemo_auto_mapping.core import *


def config():
 c=yaml.safe_load((Path(__file__).resolve().parents[1]/'config/room.yaml').read_text())
 c.update(boundary_overrun_m=0.,planning_boundary_buffer_m=0.)  # Legacy geometry regressions.
 return c
def grid(a,res=.05):return Grid(a,res,(0.,0.))
def maps():
 a=np.full((100,120),-1,dtype=np.int16);a[10:90,10:90]=0;a[10:90,10]=100;a[10,10:90]=100;a[89,10:90]=100
 return grid(a),grid(np.where(a<0,-1,np.where(a>0,100,0)).astype(np.int16))


def test_frontier_goals_stay_in_observed_clear_space():
 c=config();m,cost=maps();r=frontier_candidates(m,cost,[2.,2.,0],c)
 assert r['frontier_components']>0 and r['candidates']
 p=r['candidates'][0];assert m.value(p['x'],p['y'])==0
 assert p['x']<4.5 and check_path([(2,2),(p['x'],p['y'])],m,c)[0]


def test_visited_nearest_view_does_not_hide_other_views_of_same_frontier():
 c=config();m,cost=maps();pose=[2.,2.,0.]
 original=frontier_candidates(m,cost,pose,c)['candidates'][0]
 memory=ReachedViewpoints();memory.remember(original)
 updated=frontier_candidates(m,cost,pose,c,visited_views=memory.rows)
 assert updated['frontier_components']==1 and updated['candidates']
 alternative=updated['candidates'][0]
 assert memory.available(alternative)
 assert not pose_near(pose,[alternative[k] for k in ('x','y','yaw')],.10,.15)
 assert check_path([pose[:2],(alternative['x'],alternative['y'])],m,c)[0]


def test_farther_view_observes_narrow_opening_without_entering_it():
 c=config();a=np.full((120,140),100,dtype=np.int16)
 # A wide room leads to a 30 cm wide, 1 m long opening. The robot
 # must observe its unknown end from the room, never drive into the gap.
 a[10:110,10:80]=0;a[58:64,80:100]=0;a[58:64,100:]=-1
 m=grid(a);pose=[2.,3.,0.]
 near=frontier_candidates(m,m,pose,{**c,'frontier_max_standoff_m':.8})
 assert near['frontier_components']==1 and not near['candidates']
 far=frontier_candidates(m,m,pose,c)
 assert far['frontier_components']==1 and far['candidates']
 p=far['candidates'][0]
 assert p['extended_view'] and .8<p['view_distance_m']<=1.5
 assert p['x']<4.0 and check_path([pose[:2],(p['x'],p['y'])],m,c)[0]
 assert not CompletionGate(1).update(100,far['frontier_components'],0,10)
 # A screen across the opening invalidates the same distant views.
 a[58:64,80]=100
 blocked=frontier_candidates(m,m,pose,c)
 assert blocked['frontier_components']==1 and not blocked['candidates']


def test_view_distance_config_has_safe_default_and_covers_near_band():
 c=config();c.pop('frontier_max_standoff_m')
 assert validate_config(c)['frontier_max_standoff_m']==1.5
 for distance in [.7,3.1,float('nan')]:
  with pytest.raises(ValueError):validate_config({**c,'frontier_max_standoff_m':distance})
 with pytest.raises(ValueError):validate_config({**c,'frontier_standoff_m':.6,'frontier_max_standoff_m':.8})


def test_closed_room_has_no_frontier_but_wall_occluded_unknown_does_not_count():
 c=config();m,cost=maps();m.data[10:90,89]=100;cost.data[10:90,89]=100
 r=frontier_candidates(m,cost,[2,2,0],c);assert r['frontier_components']==0


def test_blocked_frontier_is_not_completion():
 c=config();m,cost=maps();cost.data[:]=100;r=frontier_candidates(m,cost,[2,2,0],c)
 assert r['frontier_components']>0 and not r['candidates'] and r['blocked_components']>0
 gate=CompletionGate(20)
 assert not gate.update(0,r['frontier_components'],0,10)
 assert not gate.update(100,r['frontier_components'],0,10)


def test_completion_requires_stability_and_no_failed_targets():
 g=CompletionGate(20);assert not g.update(0,0,0,10);assert not g.update(10,1,0,10)
 assert not g.update(11,0,0,10);assert not g.update(31,0,1,10);assert not g.update(32,0,0,10)
 assert g.update(53,0,0,10)
 assert not g.update(54,0,0,11)


def test_temporary_blockage_can_retry_and_does_not_become_permanent_on_first_failure():
 book=RetryBook(15,3);goal={'x':1.,'y':2.};book.fail(goal,0,'person');assert not book.available(goal,14);assert book.available(goal,15);assert book.exhausted()==0
 book.fail(goal,16,'person');assert book.available(goal,31);book.success(goal);assert not book.rows


def test_already_arrived_goal_cannot_trap_frontier_selection():
    # Same failure as the recorded mission: a target inside Nav2's arrival
    # tolerance must not repeatedly win against another reachable frontier.
    here=[3.40913745,-.68900116,1.28515976]
    near={'x':3.47473785,'y':-.66239445,'yaw':1.34834906,
          'frontier_x':3.63307118,'frontier_y':.03760556}
    far={'x':4.5,'y':-.7,'yaw':0.,'frontier_x':5.,'frontier_y':-.7}
    reached=ReachedViewpoints();retry=RetryBook(15,3)
    assert selectable_frontiers([near,far],here,reached,retry,0)==[far]
    assert not retry.rows  # A visited viewpoint is not a failed frontier.
    assert selectable_frontiers([near,far],here,reached,retry,10)==[far]
    assert not CompletionGate(1).update(100,2,0,10)


def test_viewpoint_memory_allows_new_view_and_survives_resume():
    import json
    goal={'x':1.,'y':2.,'yaw':math.pi-.02,'frontier_x':1.5,'frontier_y':2.}
    reached=ReachedViewpoints();reached.remember(goal)
    restored=ReachedViewpoints(json.loads(json.dumps(reached.rows)))
    assert not restored.available({**goal,'x':1.05,'yaw':-math.pi+.02})
    assert restored.available({**goal,'x':1.4})
    assert restored.available({**goal,'yaw':goal['yaw']+1.})
    restored.reconcile([[1.5,2.]])
    restored.reconcile([]);restored.reconcile([]);assert restored.rows
    restored.reconcile([]);assert not restored.rows


def test_near_position_still_allows_needed_turn_and_uses_goal_tolerances():
    goal={'x':0.,'y':0.,'yaw':1.}
    reached=ReachedViewpoints();retry=RetryBook(15,3)
    assert selectable_frontiers([goal],[0.,0.,0.],reached,retry,0)==[goal]
    assert selectable_frontiers([goal],[.15,0.,1.],reached,retry,0,.2,.1)==[]


def test_initial_health_must_remain_stable_across_startup_hiccup():
    gate=StableInputs(3.)
    assert not gate.update(0.,True)
    assert not gate.update(.2,False)
    assert not gate.update(1.,True)
    assert not gate.update(3.9,True)
    assert gate.update(4.,True)
    assert not gate.update(4.1,False)  # This never grants a runtime timeout grace.


def test_startup_stability_is_bounded_and_old_configs_get_safe_default():
    c=config();c.pop('startup_ready_stable_s',None)
    assert validate_config(c)['startup_ready_stable_s']==3.
    c['startup_ready_stable_s']=0.
    with pytest.raises(ValueError):validate_config(c)


def test_paths_check_intermediate_cells_and_footprint_boundary():
 c=config();m=grid(np.zeros((120,120),dtype=np.int16));m.data[40:80,60]=100
 assert not check_path([(1,3),(5,3)],m,c)[0]
 c['mode']='rectangle';c['rectangle']=[-1,4,-1,4]
 assert not check_path([(1,1),(4,1)],m,c)[0]
 assert check_path([(1,1),(2,1)],m,c)[0]


def test_room_extent_is_not_rectangle_coverage():
 c=config();assert envelope(c)==[-50.,50.,-50.,50.]
 c['mode']='rectangle';assert envelope(c)==[-3.,3.,-3.,3.]
 validate_config(c)


def test_reject_invalid_or_unsafe_runtime_config():
 for key,value in [('linear_speed_m_s',.3),('max_duration_s',float('nan')),('resolution_m',.1),('robot_radius_m',.1),('auto_return_to_start','yes')]:
  c=config();c[key]=value
  with pytest.raises(ValueError):validate_config(c)
 c=config();c.update(mode='rectangle',rectangle=[0,6,0,6])
 with pytest.raises(ValueError):validate_config(c)


def test_rectangle_ignores_frontiers_outside_body_permitted_region():
 c=config();c.update(mode='rectangle',rectangle=[-1.,3.,-1.,5.]);m,cost=maps()
 r=frontier_candidates(m,cost,[2.,2.,0],c);assert r['frontier_components']==0


def test_slow_accumulated_map_growth_resets_completion():
    g=CompletionGate(20)
    for t in range(0,41,2):
        assert not g.update(t,0,0,10+t*.01)


def test_long_frontier_uses_bounded_progress_along_checked_path():
    end={'x':2.,'y':2.,'yaw':0.}
    p=approach_goal([(0,0),(2,0),(2,2)],end,3.)
    assert p['x']==2 and p['y']==1 and p['yaw']==math.pi/2
    assert approach_goal([(1,1),(2,2)],end,3.)==end


def test_failures_remain_while_frontier_exists_and_retire_only_after_resolution():
    b=RetryBook(5,3);g={'x':1.,'y':2.,'frontier_x':1.4,'frontier_y':2.}
    b.fail(g,0,'person');b.reconcile([[1.4,2.]]);assert b.rows
    b.reconcile([]);b.reconcile([]);assert b.rows
    b.reconcile([]);assert not b.rows


def corner_config():
    c=config();c.update(mode='rectangle',rectangle=[0.,6.,-9.,0.],rectangle_anchor='start_corner');return validate_config(c)


def test_left_extension_is_inside_mask_and_supervisor_without_rear_strip():
    c=corner_config();c['rectangle']=[0.,6.,-9.,1.];validate_config(c)
    assert envelope(c)==[-.45,6.,-9.,1.]
    assert permitted_center(2.,.6,c) and permitted_space(2.,.9,c)
    assert not permitted_center(2.,.8,c) and not permitted_space(2.,1.1,c)
    assert permitted_center(0.,0.,c,True)
    assert not permitted_center(-.01,-4.,c,True)
    assert not permitted_space(-.1,-4.,c,True)


def test_corner_bounds_convert_user_right_forward_and_only_allow_local_entry():
    c=corner_config();assert envelope(c)==[-.45,6.,-9.,.45]
    assert permitted_center(0.,0.,c,True)
    assert not permitted_center(0.,0.,c,False)
    assert permitted_center(.5,-.5,c,False)
    # The corner patch cannot expand the complete left or rear boundary strips.
    for p in [(2.,.01),(-.01,-2.),(-.2,0.),(6.,-2.),(2.,-9.)]:
        assert not permitted_center(*p,c,True),p


def test_corner_entry_connects_to_interior_but_not_outside_paths():
    c=corner_config();m=Grid(np.zeros((240,200),dtype=np.int16),.05,(-2.,-10.))
    assert check_path([(0,0),(.5,-.5),(2,-2)],m,c,True)[0]
    assert not check_path([(0,0),(.5,-.5)],m,c,False)[0]
    assert not check_path([(0,0),(0,-2)],m,c,True)[0]
    assert not check_path([(0,0),(2,0)],m,c,True)[0]


def test_corner_frontiers_use_patch_only_for_transit_not_exploration_goals():
    c=corner_config();a=np.full((240,200),-1,dtype=np.int16);a[10:220,10:100]=0
    m=Grid(a,.05,(-2.,-10.));r=frontier_candidates(m,m,[0,0,0],c,True)
    assert r['start_safe'] and r['candidates']
    assert all(permitted_center(g['x'],g['y'],c) for g in r['candidates'])


def test_corner_mask_rounding_keeps_origin_free_and_rejects_far_edge():
    c=corner_config()
    for x in [-.025,.025]:
        for y in [-.025,.025]:assert permitted_center(x,y,c,True,extra_pad=.05/math.sqrt(2))
    assert not permitted_center(0.,-2.,c,True,extra_pad=.05/math.sqrt(2))


def test_corner_entry_rejects_invalid_dimensions_and_unsafe_body_config():
    for b in [[0.,1.,-9.,0.],[0.,6.,9.,0.],[-1.,6.,-9.,0.],[0.,float('inf'),-9.,0.]]:
        c=config();c.update(mode='rectangle',rectangle=b,rectangle_anchor='start_corner')
        with pytest.raises(ValueError):validate_config(c)
    c=corner_config();c['boundary_margin_m']=.3
    with pytest.raises(ValueError):validate_config(c)


def test_keepout_uses_physical_boundary_while_centres_keep_body_inset():
    c=corner_config()
    # The complete padded footprint at the origin fits in the temporary patch.
    for x,y in [(.17,.14),(.17,-.14),(-.175,-.14),(-.175,.14)]:
        assert permitted_space(x,y,c,True,extra_pad=.05/math.sqrt(2))
    # The main physical mask remains free up to its wall; the independent
    # centre/path checks require the body and boundary margin to fit inside it.
    assert permitted_space(2.,-.1,c,True)
    assert not permitted_center(2.,-.1,c,True)
    assert not permitted_space(2.,.1,c,True)
    assert not permitted_space(-.1,-2.,c,True)


def test_new_defaults_finish_early_and_budget_return_separately():
    c=validate_config(config());assert c['max_duration_s']==600 and c['return_timeout_s']==180
    assert c['auto_return_to_start'] and c['completion_stable_s']==12
    c['max_duration_s']=3600
    with pytest.raises(ValueError):validate_config(c)


def test_home_pose_requires_position_and_wrapped_heading():
    assert pose_near([.02,-.03,-math.pi+.01],[0.,0.,math.pi-.01],.15,.2)
    assert not pose_near([.2,0.,0.],[0.,0.,0.],.15,.2)
    assert not pose_near([0.,0.,.4],[0.,0.,0.],.15,.2)


def test_return_reopens_only_the_home_patch_for_checked_paths():
    c=corner_config();m=Grid(np.zeros((240,200),dtype=np.int16),.05,(-2.,-10.))
    path=[(2.,-2.),(.5,-.5),(0.,0.)]
    assert not check_path(path,m,c,False)[0]
    assert check_path(path,m,c,True)[0]
    assert not check_path([(2,-2),(-.2,-2),(0,0)],m,c,True)[0]


def test_corner_return_uses_inner_waypoint_and_original_final_heading():
    c=corner_config();home=[-.01,0.,.2];targets=home_waypoints([2.,-6.,-1.],home,c)
    assert len(targets)==2 and targets[-1]==home and permitted_center(*targets[0][:2],c)
    assert home_waypoints([0.,0.,1.],home,c)==[home]
    m=Grid(np.zeros((240,200),dtype=np.int16),.05,(-2.,-10.))
    assert not check_path([(2.,-6.),home[:2]],m,c,True)[0]
    assert check_path([(2.,-6.),targets[0][:2],home[:2]],m,c,True)[0]


def test_path_cannot_enter_fixed_collision_stop_box_near_a_table_leg():
    c=config();m=Grid(np.zeros((160,160),dtype=np.int16),.05,(-4.,-4.))
    # A pole 29 cm ahead / 13 cm left is outside the former body radius,
    # but lies inside PolygonStop. Reject it before dispatching navigation.
    row,col=m.cell(.29,.13);m.data[row,col]=100
    assert not check_path([(0.,0.),(-.5,0.)],m,c)[0]
    assert obstacle_clearance(c)>=math.hypot(.30,.23)+.05


def test_buffer_changes_transit_not_frontier_extent_and_keeps_outer_stop():
 c=corner_config();c.update(rectangle=[0.,6.,-9.,1.],boundary_overrun_m=1.,planning_boundary_buffer_m=.25)
 validate_config(c)
 assert envelope(c)==[-1.,7.,-10.,2.]
 assert permitted_center(5.713,-1.348,c)
 assert permitted_center(6.6,-2.,c) and not permitted_center(6.7,-2.,c)
 m=Grid(np.zeros((300,240),dtype=np.int16),.05,(-3.,-12.))
 assert check_path([(5.5,-2.),(6.3,-2.)],m,c)[0]
 assert not check_path([(5.5,-2.),(6.5,-2.)],m,c)[0]
 assert not permitted_space(7.01,-2.,c)
 a=np.full((300,240),-1,dtype=np.int16);a[20:280,20:190]=0
 g=Grid(a,.05,(-3.,-12.));r=frontier_candidates(g,g,[2.,-2.,0.],c)
 nominal=dict(c,boundary_overrun_m=0.)
 assert all(permitted_center(v['x'],v['y'],nominal) for v in r['candidates'])


def test_exhausted_or_cooling_view_selects_alternative_before_argmin():
 c=config();m,cost=maps();pose=[2.,2.,0.]
 original=frontier_candidates(m,cost,pose,c)['candidates'][0]
 for failures,retry_at in [(3,0.),(1,200.)]:
  row=dict(original,failures=failures,retry_at=retry_at)
  r=frontier_candidates(m,cost,pose,c,retry_rows=[row],now=100.)
  assert r['candidates']
  alt=r['candidates'][0]
  assert math.hypot(alt['x']-original['x'],alt['y']-original['y'])>=.4
 r=frontier_candidates(m,cost,pose,c,retry_rows=[dict(original,failures=1,retry_at=90.)],now=100.)
 assert r['candidates'][0]==original


def test_legacy_config_has_no_silent_boundary_expansion():
 c=config();c.pop('boundary_overrun_m');c.pop('planning_boundary_buffer_m')
 validate_config(c)
 assert c['boundary_overrun_m']==0 and c['planning_boundary_buffer_m']==0
 for bad in [-.1,1.01,float('nan')]:
  c['boundary_overrun_m']=bad
  with pytest.raises(ValueError):validate_config(c)
