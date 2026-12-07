from tests.support import WorkshopCase, scenario


class ReleaseTests(WorkshopCase):
    def test_unclipped_mix_release(self):
        seal = self.sealed([2, 4], [1, 2], effective=2)
        program = self.publish([3, 5])
        audition = self.audition(seal, program)
        self.assertEqual([4, 7], audition['samples'])
        issued = self.post('/films', request_id='edit-1', audition_id=audition['id'])
        self.assertEqual([4, 7], issued['film']['samples'])
        self.assertEqual((seal['id'], program['id']), (issued['film']['seal_id'], issued['film']['program_id']))
        self.assertEqual(issued, self.get('/films', film_id=issued['film']['id']))
        entries = self.get('/closeout', shift='evening')['entries']
        self.assertEqual([issued['receipt']], entries)
        scenario('V6', {'observed_meter': [5, 8], 'actual': [4, 6], 'replacement': [3, 5]},
                 [4, 7], audition['samples'], {'samples': [4, 7], 'entries': 1},
                 {'samples': issued['film']['samples'], 'entries': len(entries)},
                 ['editing/alignment.py', 'editing/mix.py', 'release/issue.py', 'release/receipt.py'],
                 'The two interior readings identify voice [1,2], then adding [3,5] yields [4,7].')

    def test_absolute_alignment(self):
        seal = self.sealed([4, 4], [1, 2])
        shifted = self.publish([3, 5], start=6)
        refused = self.audition(seal, shifted, status=422)
        self.assertEqual('range_mismatch', refused['error']['code'])
        common = self.audition(seal, shifted, start=6, stop=7)
        self.assertEqual((6, 7, [5]), (common['start'], common['stop'], common['samples']))

    def test_original_request_retry_and_changed_audition_conflict(self):
        seal = self.sealed([4, 4], [1, 2])
        first = self.audition(seal, self.publish([3, 5]))
        second = self.audition(seal, self.publish([1, 1]))
        issued = self.post('/films', request_id='retry', audition_id=first['id'])
        self.reopen()
        retry = self.post('/films', request_id='retry', audition_id=first['id'])
        self.assertEqual(issued, retry)
        conflict = self.post('/films', status=409, request_id='retry', audition_id=second['id'])
        self.assertEqual('request_conflict', conflict['error']['code'])
        self.assertEqual([issued['receipt']], self.get('/closeout', shift='evening')['entries'])
        self.assertEqual(issued, self.get('/films', film_id=issued['film']['id']))

    def test_ambiguous_mix_has_no_receipt(self):
        seal = self.sealed([4, 4], [1, 7])
        self.assertEqual([5, 10], seal['meter'])
        program = self.publish([0, 0])
        refusal = self.audition(seal, program, status=409)
        audition = refusal['audition']
        self.assertEqual('mix_undetermined', refusal['error']['code'])
        self.assertEqual(('undetermined', None, [6]),
                         (audition['status'], audition['samples'], audition['uncertain_positions']))
        self.assertEqual(audition, self.get('/auditions', audition_id=audition['id']))
        issue = self.post('/films', status=409, request_id='blocked', audition_id=audition['id'])
        self.assertEqual('mix_undetermined', issue['error']['code'])
        entries = self.get('/closeout', shift='evening')['entries']
        self.assertEqual([], entries)
        self.assertEqual('film_not_found', self.get('/films', status=404, film_id=1)['error']['code'])
        scenario('V7', {'meter': [5, 10], 'actual': [4, 4], 'replacement': [0, 0]},
                 {'samples': None, 'uncertain': [6]},
                 {'samples': audition['samples'], 'uncertain': audition['uncertain_positions']},
                 {'issue': 'mix_undetermined', 'entries': []},
                 {'issue': issue['error']['code'], 'entries': entries},
                 ['editing/mix.py', 'editing/audition.py', 'release/issue.py', 'release/closeout.py'],
                 'Voice at 5 is 1; at 6, both voice 6 and voice 7 fit the meter and differ after a silent replacement.')

    def test_collect_keeps_original_output(self):
        seal = self.sealed([2, 4], [1, 2], effective=2)
        old_program = self.publish([3, 5])
        audition = self.audition(seal, old_program)
        issued = self.post('/films', request_id='original', audition_id=audition['id'])
        revised = self.patch('/drafts', draft_id=old_program['draft_id'], expected_revision=1,
                             start=5, samples=[8, 8])
        new_program = self.post('/programs', draft_id=revised['id'], revision=revised['revision'], start=5, stop=7)
        self.assertEqual([9, 10], self.audition(seal, new_program)['samples'])
        self.reopen()
        collected = self.get('/films', film_id=issued['film']['id'])
        self.assertEqual([4, 7], collected['film']['samples'])
        self.assertEqual((old_program['id'], seal['id']), (collected['film']['program_id'], collected['film']['seal_id']))
        self.assertEqual(issued, collected)
        self.post('/stations', shift='morning', position='台一')
        self.assertEqual([], self.get('/closeout', shift='morning')['entries'])
        self.assertEqual([issued['receipt']], self.get('/closeout', shift='evening')['entries'])
        self.assertEqual('shift_not_found', self.get('/closeout', status=404, shift='unknown')['error']['code'])
