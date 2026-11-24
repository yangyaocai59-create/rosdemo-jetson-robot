"""Delegate existing search operations without adding a motion path."""
from framework.policy import effective_search_policy

class SearchSkills:
 def __init__(self,navigate,observe,policy=None,*,stop_and_verify=None,verify_return=None,save_visual_evidence=None):
  self._save_visual_evidence=save_visual_evidence;self._navigate=navigate;self._observe=observe;self._stop_and_verify=stop_and_verify;self._verify_return=verify_return;self.policy=policy if policy is not None else effective_search_policy()
 def navigate_to(self,pose,*,watch_candidates=False):
  return self._navigate(pose,watch_candidates=watch_candidates)
 def observe_target(self):return self._observe()
 def return_to_departure(self,pose):
  # Navigation success is not sufficient proof of reaching the departure pose.
  # The injected verifier owns fresh localization and tolerance checks; it runs
  # after navigate and propagates its errors before the caller records return.
  result=self._navigate(pose)
  if self._verify_return is not None:self._verify_return(pose)
  return result
 def save_visual_evidence(self,confirmation):
  if self._save_visual_evidence is None:raise RuntimeError('visual evidence skill is unavailable')
  return self._save_visual_evidence(confirmation)
 def stop_and_verify(self):
  # This is the existing fresh four-wheel check, not a stop command or proof
  # that an independently owned navigation goal has reached its terminal state.
  if self._stop_and_verify is None:raise RuntimeError('wheel-stop verifier is unavailable')
  return self._stop_and_verify()

class LegacySearchSkills:
 """Explicit compatibility path to the same previously verified callbacks."""
 def __init__(self,navigate,observe,policy=None,*,stop_and_verify=None,verify_return=None,save_visual_evidence=None):
  self._save_visual_evidence=save_visual_evidence;self.navigate_to=navigate;self.observe_target=observe;self._navigate=navigate;self._verify_return=verify_return;self._stop_and_verify=stop_and_verify;self.policy=policy if policy is not None else effective_search_policy()
 def return_to_departure(self,pose):
  result=self._navigate(pose)
  if self._verify_return is not None:self._verify_return(pose)
  return result
 def save_visual_evidence(self,confirmation):
  if self._save_visual_evidence is None:raise RuntimeError('visual evidence skill is unavailable')
  return self._save_visual_evidence(confirmation)
 def stop_and_verify(self):
  if self._stop_and_verify is None:raise RuntimeError('wheel-stop verifier is unavailable')
  return self._stop_and_verify()

def make_search_skills(navigate,observe,mode,*,policy=None,stop_and_verify=None,verify_return=None,save_visual_evidence=None):
 if mode=='delegate':return SearchSkills(navigate,observe,policy,stop_and_verify=stop_and_verify,verify_return=verify_return,save_visual_evidence=save_visual_evidence)
 if mode=='legacy':return LegacySearchSkills(navigate,observe,policy,stop_and_verify=stop_and_verify,verify_return=verify_return,save_visual_evidence=save_visual_evidence)
 raise ValueError('ROSDEMO_SEARCH_SKILLS_ADAPTER must be delegate or legacy')
