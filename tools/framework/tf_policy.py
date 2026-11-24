"""Use the stricter of local policy and the supervisor's advertised limit."""
import math
from framework.policy import POLICY

def max_age(state):
    value=state.get('tf_max_age_s',.7)
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<=0:
        value=.7
    return min(POLICY['localization']['max_tf_age_s'],value)
