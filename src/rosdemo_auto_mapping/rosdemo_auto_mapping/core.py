"""ROS-independent geometry and frontier decisions. SI units throughout."""
from dataclasses import dataclass
import math
import numpy as np
from scipy.ndimage import binary_dilation, distance_transform_edt, label

CROSS=np.array([[0,1,0],[1,1,1],[0,1,0]],dtype=bool)


def validate_config(c):
    c.setdefault('boundary_overrun_m',0.0)  # Legacy saved sessions keep their bounds.
    c.setdefault('planning_boundary_buffer_m',0.0)
    c.setdefault('stationary_mapping_hz',1.0)
    c.setdefault('obstacle_clearance_m',.45)
    c.setdefault('frontier_max_standoff_m',1.5)
    for key,value in {'startup_timeout_s':60.,'startup_motion_timeout_s':30.,'startup_ready_stable_s':3.,
        'return_timeout_s':180.,'return_retry_delay_s':5.,'return_max_attempts':6,
        'return_xy_tolerance_m':.15,'return_yaw_tolerance_rad':.20}.items():c.setdefault(key,value)
    if c.get('mode') not in ('room','rectangle'):raise ValueError('mode must be room or rectangle')
    for k,lo,hi in [('safety_extent_m',2,100),('max_duration_s',30,3600),
       ('linear_speed_m_s',.01,.15),('angular_speed_rad_s',.05,.40),
       ('resolution_m',.05,.05),('stationary_mapping_hz',.2,1.),('robot_radius_m',.22,.40),('obstacle_clearance_m',.45,1.),('boundary_margin_m',.05,1),
       ('frontier_min_length_m',.1,3),('frontier_standoff_m',.2,1.5),('plan_period_s',1,10),
       ('frontier_max_standoff_m',.8,3.),
       ('boundary_overrun_m',0,1),('planning_boundary_buffer_m',0,.5),('completion_stable_s',5,180),('blocked_timeout_s',10,600),('retry_delay_s',5,120),
       ('goal_timeout_s',15,300),('checkpoint_interval_s',60,900),
       ('startup_timeout_s',10,180),('startup_motion_timeout_s',10,120),('startup_ready_stable_s',1,10),
       ('return_timeout_s',5,600),('return_retry_delay_s',.2,30),
       ('return_xy_tolerance_m',.05,.3),('return_yaw_tolerance_rad',.05,.4)]:
        v=c.get(k)
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not lo<=v<=hi:
            raise ValueError(f'{k} must be finite, in [{lo},{hi}]')
    b=c.get('rectangle')
    if c['frontier_max_standoff_m']<c['frontier_standoff_m']+.4:
        raise ValueError('frontier_max_standoff_m must cover the normal observation band')
    if not isinstance(b,list) or len(b)!=4 or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in b) or b[0]>=b[1] or b[2]>=b[3]:raise ValueError('rectangle must be [xmin,xmax,ymin,ymax] metres')
    anchor=c.get('rectangle_anchor','map')
    if anchor not in ('map','start_corner'):raise ValueError('rectangle_anchor must be map or start_corner')
    if anchor=='start_corner':
        if c['mode']!='rectangle' or b[0]!=0 or b[3]<0:raise ValueError('start_corner requires ROS bounds [0,forward,-right,left], left >= 0')
        pad=c['robot_radius_m']+c['boundary_margin_m']
        if min(b[1],-b[2])<max(1.5,4*pad):raise ValueError('Corner rectangle is too small for safe entry')
        if pad>=.45:raise ValueError('Corner entry requires body radius + boundary margin < 0.45 m')
    if c['mode']=='rectangle':
        pad=c['robot_radius_m']+c['boundary_margin_m']
        if anchor=='map' and (not b[0]+pad<0<b[1]-pad or not b[2]+pad<0<b[3]-pad):raise ValueError('New-session origin must be safely inside rectangle; use --forward/--right for a corner start')
        if max(abs(v) for v in b)>c['safety_extent_m']:raise ValueError('Rectangle exceeds safety_extent_m')
    if type(c.get('max_goal_attempts')) is not int or not 1<=c['max_goal_attempts']<=6:raise ValueError('max_goal_attempts must be integer 1..6')
    if not isinstance(c.get('record_rosbag'),bool):raise ValueError('record_rosbag must be boolean')
    if not isinstance(c.get('auto_return_to_start'),bool):raise ValueError('auto_return_to_start must be boolean')
    if type(c['return_max_attempts']) is not int or not 1<=c['return_max_attempts']<=6:raise ValueError('return_max_attempts must be integer 1..6')
    if c['auto_return_to_start'] and c['max_duration_s']+c['return_timeout_s']>3600:raise ValueError('Exploration + return must fit within the supervisor one-hour limit')
    return c


def pose_near(pose,target,xy_tolerance,yaw_tolerance):
    if pose is None or target is None:return False
    return math.hypot(pose[0]-target[0],pose[1]-target[1])<=xy_tolerance and abs(math.atan2(math.sin(pose[2]-target[2]),math.cos(pose[2]-target[2])))<=yaw_tolerance


def obstacle_clearance(c):return max(c['robot_radius_m'],c.get('obstacle_clearance_m',.45))


def configure_planning_clearance(nav,c):
    """Plan around the existing stop box; leave actual local footprint/gates alone.

    Navfn uses inscribed inflation, so a larger obstacle radius must be applied
    to the GLOBAL planning costmap as well as the independent path checker.
    """
    collision=nav['collision_monitor']['ros__parameters']['PolygonStop']
    points=collision['points'];stop_radius=max(math.hypot(x,y) for x,y in zip(points[::2],points[1::2]))
    clearance=obstacle_clearance(c)
    if clearance<stop_radius+.05:raise ValueError('Planning clearance must enclose the unchanged collision-stop polygon with 5 cm margin')
    global_cost=nav['global_costmap']['global_costmap']['ros__parameters']
    global_cost.update(footprint='[]',footprint_padding=0.0,robot_radius=clearance+c['resolution_m'])
    global_cost['inflation_layer']['inflation_radius']=max(global_cost['inflation_layer']['inflation_radius'],clearance+c['resolution_m']+.2)
    return nav


def home_waypoints(pose,home,c):
    # An inner corner waypoint prevents a long diagonal route from clipping
    # the inset centre boundary before reaching the small home-access patch.
    if c.get('rectangle_anchor')=='start_corner' and math.hypot(pose[0]-home[0],pose[1]-home[1])>c['return_xy_tolerance_m']:
        d=1.5*(c['robot_radius_m']+c['boundary_margin_m'])
        return [[d,-d,math.atan2(home[1]+d,home[0]-d)],list(home)]
    return [list(home)]


def movement_bounds(c):
    if c['mode']!='rectangle':return [-c['safety_extent_m'],c['safety_extent_m'],-c['safety_extent_m'],c['safety_extent_m']]
    b=c['rectangle'];d=c.get('boundary_overrun_m',0.)
    return [max(-c['safety_extent_m'],b[0]-d),min(c['safety_extent_m'],b[1]+d),
            max(-c['safety_extent_m'],b[2]-d),min(c['safety_extent_m'],b[3]+d)]


def planning_buffer(c):
    return min(c.get('planning_boundary_buffer_m',0.),c.get('boundary_overrun_m',0.)) if c['mode']=='rectangle' else 0.


def envelope(c):
    if c['mode']!='rectangle':return [-c['safety_extent_m'],c['safety_extent_m'],-c['safety_extent_m'],c['safety_extent_m']]
    b=movement_bounds(c)
    # Broad independent supervisor envelope includes the explicit start patch.
    # The task manager and both keepout filters enforce the tighter union.
    if c.get('rectangle_anchor')=='start_corner':b[0]=min(b[0],-.45);b[3]=max(b[3],.45)
    return b


def permitted_center(x,y,c,include_start=False,extra_pad=0.):
    """Vector/scalar membership; corner exception is local, never a whole strip.

    The initial patch permits at most 45 cm of padded-body extent behind/left
    of the start. It closes after entry and reopens locally for checked return.
    """
    b=movement_bounds(c)
    pad=c['robot_radius_m']+c['boundary_margin_m']
    allowed=(x>=b[0]+pad+extra_pad)&(x<=b[1]-pad-extra_pad)&(y>=b[2]+pad+extra_pad)&(y<=b[3]-pad-extra_pad)
    if include_start and c['mode']=='rectangle' and c.get('rectangle_anchor')=='start_corner':
        outward=.45-pad
        allowed |= (x>=-outward+extra_pad)&(x<=2*pad-extra_pad)&(y>=-2*pad+extra_pad)&(y<=outward-extra_pad)
    return allowed


def permitted_space(x,y,c,include_start=False,extra_pad=0.):
    """Physical keepout boundary; do not erode by the robot radius twice.

    Nav2 collision-checks its full footprint against this mask. Candidate,
    path and runtime centre checks separately enforce the body inset above.
    """
    b=movement_bounds(c)
    allowed=(x>=b[0]+extra_pad)&(x<=b[1]-extra_pad)&(y>=b[2]+extra_pad)&(y<=b[3]-extra_pad)
    if include_start and c.get('rectangle_anchor')=='start_corner':
        inward=3*(c['robot_radius_m']+c['boundary_margin_m'])
        allowed |= (x>=-.45+extra_pad)&(x<=inward-extra_pad)&(y>=-inward+extra_pad)&(y<=.45-extra_pad)
    return allowed


def inside(x,y,b,pad=0.):
    return b[0]+pad<=x<=b[1]-pad and b[2]+pad<=y<=b[3]-pad


@dataclass
class Grid:
    data: np.ndarray
    resolution: float
    origin: tuple
    def cell(self,x,y):return math.floor((y-self.origin[1])/self.resolution),math.floor((x-self.origin[0])/self.resolution)
    def world(self,r,c):return self.origin[0]+(c+.5)*self.resolution,self.origin[1]+(r+.5)*self.resolution
    def value(self,x,y):
        r,c=self.cell(x,y)
        return int(self.data[r,c]) if 0<=r<self.data.shape[0] and 0<=c<self.data.shape[1] else -1


def allowed_centers(grid,c,include_start=False,extra_pad=0.):
    rr,cc=np.indices(grid.data.shape);xx=grid.origin[0]+(cc+.5)*grid.resolution;yy=grid.origin[1]+(rr+.5)*grid.resolution
    return permitted_center(xx,yy,c,include_start,extra_pad)


def frontier_candidates(grid,costmap,pose,c,include_start=False,visited_views=(),
                        xy_tolerance=.10,yaw_tolerance=.15,retry_rows=(),now=0.):
    """Approach observed unknown edges from reachable KNOWN-free space.

    Completion can only follow zero significant eligible frontier components;
    existing but unsafe/unreachable components count as blocked, never complete.
    """
    free=grid.data==0;unknown=grid.data<0
    nominal=dict(c,boundary_overrun_m=0.)
    allowed=allowed_centers(grid,nominal)  # Explore only the requested rectangle.
    edges=free & binary_dilation(unknown,structure=CROSS) & allowed
    components,n=label(edges,np.ones((3,3),dtype=bool));clear=distance_transform_edt(np.pad(free,1,constant_values=False))[1:-1,1:-1]*grid.resolution
    safe=free & allowed_centers(grid,c,include_start,planning_buffer(c)) & (clear>=obstacle_clearance(c)+grid.resolution/math.sqrt(2))
    # Global costmap includes live obstacles, inflated costs and optional keepout.
    rr,cc=np.indices(grid.data.shape);xx=grid.origin[0]+(cc+.5)*grid.resolution;yy=grid.origin[1]+(rr+.5)*grid.resolution
    cr=np.floor((yy-costmap.origin[1])/costmap.resolution).astype(int);cl=np.floor((xx-costmap.origin[0])/costmap.resolution).astype(int)
    valid=(cr>=0)&(cr<costmap.data.shape[0])&(cl>=0)&(cl<costmap.data.shape[1]);cost=np.full(free.shape,-1,dtype=np.int16);cost[valid]=costmap.data[cr[valid],cl[valid]];safe &= (cost>=0)&(cost<99)
    regions,_=label(safe,CROSS);sr,sc=grid.cell(*pose[:2]);region=int(regions[sr,sc]) if 0<=sr<safe.shape[0] and 0<=sc<safe.shape[1] else 0
    reachable=regions==region if region else np.zeros_like(safe)
    candidates=[];locations=[];significant=0;blocked=0;details=[]
    for k in range(1,n+1):
        edge=components==k;count=int(edge.sum())
        if count*grid.resolution<c['frontier_min_length_m']:continue
        significant+=1;er,ec=np.nonzero(edge);fx,fy=grid.world(float(er.mean()),float(ec.mean()));locations.append([fx,fy])
        dist,nearest=distance_transform_edt(~edge,return_indices=True);dist*=grid.resolution
        max_view=c.get('frontier_max_standoff_m',1.5)
        eligible=reachable & allowed & (dist>=c['robot_radius_m']) & (dist<=max_view)
        r,cells=np.nonzero(eligible)
        detail={'frontier_x':fx,'frontier_y':fy,'safe_view_cells':len(r)}
        if not len(r):
            blocked+=1;detail['reason']='no_reachable_safe_view';details.append(detail);continue
        x=grid.origin[0]+(cells+.5)*grid.resolution;y=grid.origin[1]+(r+.5)*grid.resolution
        target_r,target_c=nearest[0,r,cells],nearest[1,r,cells]
        yaw=np.arctan2(target_r-r,target_c-cells)
        useful=~((np.hypot(x-pose[0],y-pose[1])<=xy_tolerance)&
                 (np.abs(np.arctan2(np.sin(yaw-pose[2]),np.cos(yaw-pose[2])))<=yaw_tolerance))
        # Exclude already-observed views BEFORE choosing one per component.
        # Otherwise a visited nearest cell hides every alternative safe cell.
        for view in visited_views:
            delta=np.arctan2(np.sin(yaw-view['yaw']),np.cos(yaw-view['yaw']))
            useful &= ~((np.hypot(x-view['x'],y-view['y'])<=.20)&(np.abs(delta)<=.25))
        # Reject unavailable views before argmin, allowing alternatives on the same edge.
        for row in retry_rows:
            if row['failures']>=c['max_goal_attempts'] or now<row['retry_at']:
                useful &= np.hypot(x-row['x'],y-row['y'])>=.4
        visible=np.ones(len(r),dtype=bool)
        steps=max(1,math.ceil(max_view/(grid.resolution*.5)))
        for alpha in np.linspace(0,1,steps+1):
            line_r=np.rint(r+(target_r-r)*alpha).astype(int)
            line_c=np.rint(cells+(target_c-cells)*alpha).astype(int)
            visible &= free[line_r,line_c]
        useful &= visible
        detail.update(visible_view_cells=int(visible.sum()),unvisited_visible_view_cells=int(useful.sum()))
        if not useful.any():
            blocked+=1;detail['reason']='no_unvisited_visible_view';details.append(detail);continue
        # Prefer the original nearby band. Only extend observation distance
        # when it has no usable view; never reduce body/obstacle clearance.
        near=useful & (dist[r,cells]<=c['frontier_standoff_m']+.4)
        selection=near if near.any() else useful
        scores=np.hypot(x-pose[0],y-pose[1])+.8*np.abs(dist[r,cells]-c['frontier_standoff_m'])+.004*cost[r,cells]
        scores[~selection]=np.inf;idx=int(np.argmin(scores))
        detail.update(reason='candidate',extended_view=not bool(near.any()));details.append(detail)
        candidates.append({'x':float(x[idx]),'y':float(y[idx]),'yaw':float(yaw[idx]),
            'frontier_x':fx,'frontier_y':fy,'frontier_length_m':count*grid.resolution,
            'view_distance_m':float(dist[r[idx],cells[idx]]),'extended_view':not bool(near.any()),
            'score':float(scores[idx])-min(count*grid.resolution,3)*.15})
    return {'candidates':sorted(candidates,key=lambda v:v['score']),'frontier_locations':locations,'frontier_details':details,'frontier_components':significant,'blocked_components':blocked,'start_safe':bool(region),'known_area_m2':float(((grid.data>=0)&allowed).sum()*grid.resolution**2),'free_area_m2':float((free&allowed).sum()*grid.resolution**2)}


def check_path(points,grid,c,include_start=False):
    """Check continuous path at <= half-cell spacing, including full-body bounds."""
    if not points:return False,'empty path'
    clear=distance_transform_edt(np.pad(grid.data==0,1,constant_values=False))[1:-1,1:-1]*grid.resolution
    prev=points[0]
    for point in points:
        steps=max(1,math.ceil(math.dist(prev[:2],point[:2])/(grid.resolution*.5)))
        for alpha in np.linspace(0,1,steps+1):
            x=prev[0]+alpha*(point[0]-prev[0]);y=prev[1]+alpha*(point[1]-prev[1]);r,col=grid.cell(x,y)
            if not permitted_center(x,y,c,include_start,planning_buffer(c)):return False,'path/body outside allowed region'
            if not (0<=r<grid.data.shape[0] and 0<=col<grid.data.shape[1]) or grid.data[r,col]!=0:return False,'path crosses unknown/occupied cell'
            if clear[r,col]<obstacle_clearance(c)+grid.resolution/math.sqrt(2):return False,'insufficient known-free obstacle / stop-zone clearance'
        prev=point
    return True,''


def approach_goal(points,final_goal,max_leg_m=3.0):
    """A bounded progress goal along a checked path, rather than a long sprint."""
    walked=0.
    for previous,current in zip(points,points[1:]):
        segment=math.dist(previous,current)
        if walked+segment>=max_leg_m and segment>0:
            alpha=(max_leg_m-walked)/segment
            return {**final_goal,'x':previous[0]+alpha*(current[0]-previous[0]),
                'y':previous[1]+alpha*(current[1]-previous[1]),
                'yaw':math.atan2(current[1]-previous[1],current[0]-previous[0])}
        walked+=segment
    return dict(final_goal)


class StableInputs:
    """A continuous healthy window before initial autonomous enable, never grace under motion."""
    def __init__(self, duration):self.duration=duration;self.since=None
    def update(self, now, healthy):
        if not healthy:self.since=None;return False
        if self.since is None:self.since=now
        return now-self.since>=self.duration


class ReachedViewpoints:
    """Remember successful views separately from failures and map completion.

    New positions/directions remain eligible. Retire a record only after its
    raw-map frontier disappears for three analyses.
    """
    def __init__(self, rows=()):
        self.rows=[]
        for row in rows:
            if not all(math.isfinite(row[k]) for k in ('x','y','yaw')):
                raise ValueError('Invalid saved viewpoint')
            self.remember(row)

    def available(self, goal):
        return not any(pose_near(
            [goal['x'],goal['y'],goal['yaw']], [v['x'],v['y'],v['yaw']], .20, .25)
            for v in self.rows)

    def remember(self, goal):
        if self.available(goal):
            self.rows.append({k:goal[k] for k in ('x','y','yaw','frontier_x','frontier_y')
                              if k in goal})

    def reconcile(self, frontier_locations):
        for row in list(self.rows):
            fx,fy=row.get('frontier_x',row['x']),row.get('frontier_y',row['y'])
            exists=any(math.hypot(x-fx,y-fy)<.8 for x,y in frontier_locations)
            row['missing_rounds']=0 if exists else row.get('missing_rounds',0)+1
            if row['missing_rounds']>=3:self.rows.remove(row)


def selectable_frontiers(candidates, pose, reached, retry, now,
                         xy_tolerance=.10, yaw_tolerance=.15):
    """Skip targets Nav2 would accept immediately at the current observed pose."""
    choices=[]
    for goal in candidates:
        if pose_near(pose,[goal['x'],goal['y'],goal['yaw']],xy_tolerance,yaw_tolerance):
            reached.remember(goal)
        if reached.available(goal) and retry.available(goal,now):choices.append(goal)
    return choices


class RetryBook:
    def __init__(self,delay,attempts):self.delay=delay;self.attempts=attempts;self.rows=[]
    def find(self,goal):return next((v for v in self.rows if math.hypot(v['x']-goal['x'],v['y']-goal['y'])<.4),None)
    def available(self,goal,now):
        v=self.find(goal);return v is None or (v['failures']<self.attempts and now>=v['retry_at'])
    def fail(self,goal,now,reason):
        v=self.find(goal)
        if v is None:v={'x':goal['x'],'y':goal['y'],'failures':0};self.rows.append(v)
        v.update(failures=v['failures']+1,retry_at=now+self.delay,reason=reason,frontier_x=goal.get('frontier_x',goal['x']),frontier_y=goal.get('frontier_y',goal['y']),missing_rounds=0)
    def success(self,goal):
        v=self.find(goal)
        if v:self.rows.remove(v)
    def reconcile(self,frontier_locations):
        # A later viewpoint may map a previously failed frontier. Retire only
        # after three analyses without that significant raw-map frontier.
        for v in list(self.rows):
            exists=any(math.hypot(x-v['frontier_x'],y-v['frontier_y'])<.8 for x,y in frontier_locations)
            v['missing_rounds']=0 if exists else v.get('missing_rounds',0)+1
            if v['missing_rounds']>=3:self.rows.remove(v)
    def exhausted(self):return sum(v['failures']>=self.attempts for v in self.rows)


class CompletionGate:
    def __init__(self,stable_s):self.stable_s=stable_s;self.since=None;self.area=None
    def update(self,now,components,failed_targets,area,healthy=True):
        if not healthy or components or failed_targets:
            self.since=None;self.area=area
        elif self.area is not None and abs(area-self.area)>.10:
            # Compare with the start of the stability window, not only the
            # previous sample; many small increments are still growing a map.
            self.since=None;self.area=area
        elif self.since is None:
            self.since=now;self.area=area
        return self.since is not None and now-self.since>=self.stable_s
