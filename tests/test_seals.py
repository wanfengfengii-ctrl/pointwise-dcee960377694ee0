from contextlib import closing

from tests.support import WorkshopCase, scenario
from workshop import connect_database


class SealTests(WorkshopCase):
    def test_retire_requires_seal(self):
        program = self.publish([4])
        sent = self.send(program)
        run = sent['run']
        take = self.capture(run, [7])['take']
        refused = self.post('/retirements', status=409, take_id=take['id'])
        self.assertEqual('seal_required', refused['error']['code'])
        self.assertEqual(sent['readback'], self.get('/readbacks', run_id=run['id']))
        self.assertFalse(self.get('/retirements', take_id=take['id'])['retired'])
        seal = self.post('/seals', take_id=take['id'])
        retired = self.post('/retirements', take_id=take['id'])
        self.assertTrue(retired['retired'])
        self.reopen()
        gone = self.get('/readbacks', status=404, run_id=run['id'])
        self.assertEqual('readback_not_found', gone['error']['code'])
        self.assertEqual(run, self.get('/runs', run_id=run['id']))
        persisted = self.get('/seals', seal_id=seal['id'])
        self.assertEqual(seal, persisted)
        self.assertEqual(seal, self.post('/seals', take_id=take['id']))
        self.assertEqual(retired, self.post('/retirements', take_id=take['id']))
        self.assertEqual(retired, self.get('/retirements', take_id=take['id']))
        scenario('V5', {'readback': [4], 'meter': [7], 'retire_before_and_after_seal': True},
                 'seal_required', refused['error']['code'], {'actual': [4], 'meter': [7], 'retired': True},
                 {'actual': persisted['actual'], 'meter': persisted['meter'], 'retired': retired['retired']},
                 ['seal/freeze.py', 'seal/lookup.py', 'seal/retire.py', 'monitor/readback.py'],
                 'The one observed sample pair survives as sealed evidence when only temporary readback is deleted.')

    def test_retirement_isolates_attempts(self):
        program = self.publish([4])
        first = self.send(program)['run']
        other = self.send(program, station=first['station_id'], effective=2)
        take = self.capture(first, [7])['take']
        self.post('/retirements', status=409, take_id=take['id'])
        self.assertEqual([4], self.get('/readbacks', run_id=first['id'])['samples'])
        self.assertEqual(other['readback'], self.get('/readbacks', run_id=other['run']['id']))
        seal = self.post('/seals', take_id=take['id'])
        self.post('/retirements', take_id=take['id'])
        self.reopen()
        self.assertEqual(other['readback'], self.get('/readbacks', run_id=other['run']['id']))
        self.assertEqual(seal, self.get('/seals', seal_id=seal['id']))
        self.get('/readbacks', status=404, run_id=first['id'])

    def test_missing_readback_does_not_close_or_seal(self):
        run = self.send(self.publish([4]))['run']
        take = self.capture(run, [7])['take']
        with closing(connect_database(self.database)) as db, db:
            db.execute('DELETE FROM readbacks WHERE run_id = ?', (run['id'],))
        refusal = self.post('/seals', status=409, take_id=take['id'])
        self.assertEqual('missing_readback', refusal['error']['code'])
        current = self.get('/takes', take_id=take['id'])
        self.assertEqual('open', current['take']['state'])
        self.assertEqual([], current['coverage']['missing'])
        self.assertEqual('seal_required', self.post('/retirements', status=409, take_id=take['id'])['error']['code'])
