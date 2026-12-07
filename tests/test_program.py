from tests.support import WorkshopCase, scenario


class ProgramTests(WorkshopCase):
    def test_frozen_monitor_playout(self):
        draft = self.post('/drafts', name='排练', start=5, samples=[2, 4])
        preview = self.post('/previews', draft_id=draft['id'], start=5, stop=7)
        program = self.post('/programs', draft_id=draft['id'], revision=preview['revision'], start=5, stop=7)
        station = self.post('/stations', shift='evening', position='台一')
        plan = self.post('/plans', station_id=station['id'], offset=0)
        sent = self.send(program, effective=2, station=station['id'])
        readback = self.get('/readbacks', run_id=sent['run']['id'])
        self.assertEqual([2, 4], preview['samples'])
        self.assertEqual([4, 6], sent['readback']['samples'])
        self.assertEqual(sent['readback'], readback)
        self.assertEqual((5, 7), (readback['start'], readback['stop']))
        self.assertEqual(program['id'], sent['run']['program_id'])
        self.assertEqual(plan['offset'], sent['run']['planned_offset'])
        self.assertEqual(0, self.get('/plans', station_id=station['id'])['offset'])
        scenario('V1', {'draft': [2, 4], 'span': [5, 7], 'plan': 0, 'effective': 2},
                 [2, 4], preview['samples'], [4, 6], readback['samples'],
                 ['program/preview.py', 'program/publish.py', 'monitor/playout.py', 'monitor/readback.py'],
                 'Coordinates 5 and 6 contain 2 and 4; the actual +2 offset produces 4 and 6.')

    def test_half_open_slice(self):
        draft = self.post('/drafts', name='校样', start=4, samples=[8, 2, 4, 9])
        preview = self.post('/previews', draft_id=draft['id'], start=5, stop=7)
        self.assertEqual((5, 7, [2, 4]), (preview['start'], preview['stop'], preview['samples']))
        one = self.post('/previews', draft_id=draft['id'], start=7, stop=8)
        self.assertEqual([9], one['samples'])

    def test_frozen_snapshot(self):
        program = self.publish([2, 4])
        changed = self.patch('/drafts', draft_id=program['draft_id'], expected_revision=program['revision'],
                             start=5, samples=[9, 4])
        self.assertEqual([9, 4], self.get('/drafts', draft_id=changed['id'])['samples'])
        self.assertEqual(program, self.get('/programs', program_id=program['id']))
        self.assertEqual([2, 4], self.send(program)['readback']['samples'])
        stale = self.post('/programs', status=409, draft_id=changed['id'], revision=program['revision'], start=5, stop=7)
        self.assertEqual('stale_revision', stale['error']['code'])

    def test_empty_excerpt_rejected(self):
        draft = self.post('/drafts', name='练习', start=5, samples=[2, 4])
        refused = self.post('/programs', status=422, draft_id=draft['id'], revision=1, start=5, stop=5)
        self.assertEqual('invalid_range', refused['error']['code'])
        self.assertNotIn('id', refused)
        self.assertEqual(draft, self.get('/drafts', draft_id=draft['id']))
        program = self.post('/programs', draft_id=draft['id'], revision=1, start=5, stop=7)
        self.assertEqual([2, 4], program['samples'])
        scenario('V2', {'samples': [2, 4], 'empty': [5, 5], 'corrected': [5, 7]},
                 'invalid_range', refused['error']['code'], [2, 4], program['samples'],
                 ['program/alignment.py', 'program/preview.py', 'program/publish.py'],
                 'An interval with identical endpoints contains zero coordinates; [5,7) contains both samples.')

    def test_playout_rejects_unknown_program_and_outside_range(self):
        station = self.post('/stations', shift='evening', position='台二')
        program = self.publish([2, 4])
        for program_id, start, status, code in (
            (999, 5, 404, 'program_not_found'), (program['id'], 4, 422, 'invalid_range'),
        ):
            with self.subTest(code=code):
                response = self.post('/runs', status=status, program_id=program_id,
                                     station_id=station['id'], start=start, stop=7, effective_offset=0)
                self.assertEqual(code, response['error']['code'])
        self.assertEqual('run_not_found', self.get('/runs', status=404, run_id=1)['error']['code'])
