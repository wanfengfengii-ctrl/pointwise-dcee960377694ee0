from tests.support import WorkshopCase, scenario


class TakeTests(WorkshopCase):
    def test_take_sealed_from_actual_monitor(self):
        program = self.publish([2, 4])
        sent = self.send(program, effective=2)
        run = sent['run']
        meter = self.post('/meter-simulations', run_id=run['id'], start=5, voice=[1, 2])
        take = self.capture(run, meter['samples'])['take']
        seal = self.post('/seals', take_id=take['id'])
        self.assertEqual([5, 8], meter['samples'])
        self.assertEqual([5, 8], seal['meter'])
        self.assertEqual([4, 6], seal['actual'])
        self.assertEqual(run['id'], seal['provenance']['run_id'])
        self.assertEqual(program['id'], seal['provenance']['program_id'])
        self.assertEqual(0, seal['provenance']['planned_offset'])
        self.assertEqual('closed', self.get('/takes', take_id=take['id'])['take']['state'])
        scenario('V3', {'bed': [2, 4], 'effective_offset': 2, 'voice': [1, 2]},
                 [5, 8], meter['samples'], [4, 6], seal['actual'],
                 ['take/meter.py', 'take/coverage.py', 'seal/provenance.py', 'seal/freeze.py'],
                 'Adding the actual offset to the bed gives [4,6]; adding voice gives [5,8].')

    def test_same_attempt_even_after_later_playout(self):
        program = self.publish([4])
        first = self.send(program)['run']
        second = self.send(program, station=first['station_id'], effective=2)['run']
        take = self.capture(first, [7])['take']
        refused = self.patch('/takes', status=409, take_id=take['id'], run_id=second['id'], start=5, samples=[7])
        self.assertEqual('run_mismatch', refused['error']['code'])
        seal = self.post('/seals', take_id=take['id'])
        self.assertEqual((first['id'], [4]), (seal['provenance']['run_id'], seal['actual']))
        self.assertEqual([6], self.get('/readbacks', run_id=second['id'])['samples'])

    def test_meter_limits(self):
        run = self.send(self.publish([0, 0, 0, 0]))['run']
        meter = self.post('/meter-simulations', run_id=run['id'], start=5, voice=[-11, -10, 10, 11])
        self.assertEqual([-10, -10, 10, 10], meter['samples'])
        invalid = self.post('/meter-simulations', status=422, run_id=run['id'], start=5, voice=[13])
        self.assertEqual('invalid_voice', invalid['error']['code'])

    def test_missing_sample_blocks_seal(self):
        run = self.send(self.publish([4, 4, 4]))['run']
        take = self.capture(run, [5])['take']
        coverage = self.patch('/takes', take_id=take['id'], run_id=run['id'], start=7, samples=[7])
        self.assertEqual((2, [6]), (coverage['count'], coverage['missing']))
        refusal = self.post('/seals', status=409, take_id=take['id'])
        self.assertEqual('missing_samples', refusal['error']['code'])
        self.assertEqual([6], refusal['error']['missing'])
        self.assertEqual('open', self.get('/takes', take_id=take['id'])['take']['state'])
        complete = self.patch('/takes', take_id=take['id'], run_id=run['id'], start=6, samples=[6])
        seal = self.post('/seals', take_id=take['id'])
        self.assertEqual([], complete['missing'])
        self.assertEqual([5, 6, 7], seal['meter'])
        scenario('V4', {'target': [5, 8], 'received': [5, 7], 'repair': [6, 6]},
                 [6], coverage['missing'], [5, 6, 7], seal['meter'],
                 ['take/coverage.py', 'take/finish.py', 'seal/freeze.py'],
                 'Set difference against positions 5,6,7 detects 6 before repair; order final values by coordinate.')

    def test_overlap_conflict_preserves_whole_chunk(self):
        run = self.send(self.publish([0, 0, 0]))['run']
        take = self.capture(run, [2], sample_start=6)['take']
        before = self.get('/takes', take_id=take['id'])
        refused = self.patch('/takes', status=409, take_id=take['id'], run_id=run['id'], start=5, samples=[1, 9, 3])
        self.assertEqual(('sample_conflict', 6), (refused['error']['code'], refused['error']['position']))
        self.assertEqual(before, self.get('/takes', take_id=take['id']))
        for _ in range(2):
            coverage = self.patch('/takes', take_id=take['id'], run_id=run['id'], start=5, samples=[1, 2, 3])
            self.assertEqual((3, []), (coverage['count'], coverage['missing']))
        seal = self.post('/seals', take_id=take['id'])
        self.assertEqual([1, 2, 3], seal['meter'])
