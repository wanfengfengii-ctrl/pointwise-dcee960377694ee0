from release.closeout import initialize_workshop
from tests.support import WorkshopCase


class PersistenceTests(WorkshopCase):
    def test_reinitialize_preserves_user_state(self):
        practice = self.publish([4])
        edited = self.patch('/drafts', draft_id=practice['draft_id'], expected_revision=1, start=5, samples=[9])
        run = self.send(practice)['run']
        take = self.capture(run, [5])['take']
        seal = self.post('/seals', take_id=take['id'])
        self.post('/retirements', take_id=take['id'])
        audition = self.audition(seal, self.publish([3]))
        issued = self.post('/films', request_id='persist', audition_id=audition['id'])
        self.assertEqual([4], issued['film']['samples'])
        initialize_workshop(self.database)
        initialize_workshop(self.database)
        self.reopen()
        self.assertEqual(edited, self.get('/drafts', draft_id=edited['id']))
        self.assertEqual(practice, self.get('/programs', program_id=practice['id']))
        self.assertEqual(seal, self.get('/seals', seal_id=seal['id']))
        self.assertEqual(issued, self.get('/films', film_id=issued['film']['id']))
        self.assertTrue(self.get('/retirements', take_id=take['id'])['retired'])
        self.get('/readbacks', status=404, run_id=run['id'])

    def test_invalid_draft_and_first_chunk_leave_no_partial_write(self):
        program = self.publish([2, 4])
        original = self.get('/drafts', draft_id=program['draft_id'])
        for samples in ([], [None, 4], [2.5, 4], [True, 4]):
            with self.subTest(samples=samples):
                refusal = self.patch('/drafts', status=422, draft_id=original['id'], expected_revision=1,
                                     start=5, samples=samples)
                self.assertEqual('invalid_value', refusal['error']['code'])
                self.assertEqual(original, self.get('/drafts', draft_id=original['id']))
        run = self.send(program)['run']
        invalid = self.post('/takes', status=422, run_id=run['id'], start=5, stop=7,
                            sample_start=5, samples=[11])
        self.assertEqual('invalid_meter', invalid['error']['code'])
        self.get('/takes', status=404, take_id=1)
        valid = self.capture(run, [3, 5])
        self.assertEqual((2, []), (valid['coverage']['count'], valid['coverage']['missing']))
