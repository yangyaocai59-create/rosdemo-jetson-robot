"""Written only; run in the next authorized offline validation window."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from framework.sensor_health import project, VISION_MESSAGES
from camera.vision_metrics import DIAGNOSIS_MESSAGES


class SensorHealth(unittest.TestCase):
    def test_known_vision_messages_match_the_detector(self):
        self.assertEqual(VISION_MESSAGES, frozenset(DIAGNOSIS_MESSAGES.values()))

    def check(self, receive=.1, source=.1):
        return {'checked_unix_s': 100, 'telemetry': {'scan': {
            'receive_age_s': receive, 'source_age_s': source}}}

    def test_cached_evidence_ages_without_new_probe(self):
        check = self.check()
        self.assertEqual(project(check, 100.2)['streams']['scan']['receipt_state'], 'recent')
        self.assertEqual(project(check, 102)['streams']['scan']['receipt_state'], 'stale')
        self.assertEqual(check['telemetry']['scan']['receive_age_s'], .1)

    def test_receipt_does_not_certify_source(self):
        row = project(self.check(source=10), 100)['streams']['scan']
        self.assertEqual(row['receipt_state'], 'recent')
        self.assertEqual(row['source_state'], 'stale')
        row = project(self.check(source=-.1), 100.3)['streams']['scan']
        self.assertEqual(row['source_state'], 'future_at_check')

    def test_missing_and_invalid_data_fail_closed_for_display(self):
        for check in (None, {}, {'checked_unix_s': True}, self.check(receive=float('nan'))):
            result = project(check, 100)
            self.assertEqual(result['streams']['scan']['receipt_state'], 'unavailable')
            self.assertFalse(result['motion_permission'])
        self.assertFalse(project(self.check(), 99)['clock_valid'])

    def test_absent_optional_camera_is_not_a_base_fault(self):
        result = project(self.check(), 100)
        self.assertEqual(result['streams']['camera']['receipt_state'], 'unavailable')
        self.assertNotIn('ready', result)

    def test_vision_diagnostics_expire_without_fabricating_live_status(self):
        message='近10秒有检测框，但没有取得有效目标深度。'
        check=self.check();check['vision_health']={'receive_age_s':.1,'diagnosis_messages':[message],
             'streams':{'color':{'rate_hz':15},'result':{'frames_with_detections':4,'frames_with_valid_depth':0}}}
        vision=project(check,100.2)['vision']
        self.assertEqual(vision['state'],'recent');self.assertEqual(vision['messages'],[message])
        self.assertEqual(vision['streams']['result']['frames_with_valid_depth'],0)
        stale=project(check,103)['vision'];self.assertEqual(stale['state'],'stale');self.assertNotIn('streams',stale)

    def test_fresh_health_message_does_not_hide_stale_individual_stream(self):
        check=self.check()
        check['vision_health']={'receive_age_s':.1,'streams':{
            'color':{'last_receive_age_s':.2,'rate_hz':15},
            'depth':{'last_receive_age_s':2.0},'result':{'last_receive_age_s':None}}}
        vision=project(check,100.3)['vision']
        self.assertEqual(vision['state'],'recent')
        self.assertEqual(vision['streams']['color']['receipt_state'],'recent')
        self.assertEqual(vision['streams']['color']['receive_age_s'],.6)
        self.assertEqual(vision['streams']['depth']['receipt_state'],'stale')
        self.assertEqual(vision['streams']['result']['receipt_state'],'unavailable')

    def test_old_health_message_cannot_make_old_stream_look_recent(self):
        check=self.check()
        check['vision_health']={'receive_age_s':1.4,'streams':{
            'color':{'last_receive_age_s':1.0},
            'depth':{'last_receive_age_s':0.0},
            'result':{'last_receive_age_s':0.1}}}
        vision=project(check,100)['vision']
        self.assertEqual(vision['state'],'recent')
        self.assertEqual(vision['streams']['color']['receive_age_s'],2.4)
        self.assertEqual(vision['streams']['color']['receipt_state'],'stale')
        self.assertTrue(vision['age_is_lower_bound'])
        self.assertFalse(vision['source_stamp_available'])

    def test_source_age_accounts_for_transport_and_future_stamp_fails_closed(self):
        check=self.check();check['vision_health']={'receive_age_s':.1,'source_age_s':1.3,
            'streams':{'color':{'last_receive_age_s':.3}}}
        vision=project(check,100.1)['vision']
        self.assertTrue(vision['source_stamp_available'])
        self.assertEqual(vision['streams']['color']['receive_age_s'],1.7)
        self.assertEqual(vision['streams']['color']['receipt_state'],'stale')
        check['vision_health']['source_age_s']=-.01
        self.assertEqual(project(check,100.1)['vision']['state'],'unavailable')

    def test_untrusted_diagnostic_payload_is_not_exported(self):
        check=self.check()
        check['telemetry']['scan'].update({'token':'secret-token','rate_hz':'secret-value',
                                         'source_age_s':10**1000})
        check['vision_health']={'receive_age_s':.1,'diagnosis_messages':['secret-token'],
            'streams':{'color':{'rate_hz':'secret-token','metadata':{'token':'secret-token'}}}}
        projected=project(check,100.2)
        self.assertNotIn('secret-token',repr(projected))
        self.assertTrue(projected['vision']['diagnostic_messages_omitted'])
        self.assertEqual(projected['streams']['scan']['source_state'],'unavailable')
        # Finite timestamps can still overflow during subtraction or addition.
        extreme=self.check(receive=1e308,source=1e308)
        extreme['checked_unix_s']=-1e308
        projected=project(extreme,1e308)
        self.assertFalse(projected['clock_valid'])
        self.assertIsNone(projected['check_age_s'])


if __name__ == '__main__':
    unittest.main()
