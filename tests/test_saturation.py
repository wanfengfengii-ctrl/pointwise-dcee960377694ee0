from tests.support import WorkshopCase


class SaturationTests(WorkshopCase):
    def test_top_meter_depends_on_actual_playout_and_selected_bed(self):
        practice = self.publish([4])
        first = self.send(practice, effective=0)['run']
        second = self.send(practice, station=first['station_id'], effective=2)['run']
        self.assertEqual((0, 0), (first['planned_offset'], second['planned_offset']))
        seals = []
        for run, actual in ((first, 4), (second, 6)):
            meter = self.post('/meter-simulations', run_id=run['id'], start=5, voice=[6])
            self.assertEqual([10], meter['samples'])
            take = self.capture(run, meter['samples'])['take']
            seal = self.post('/seals', take_id=take['id'])
            self.assertEqual([actual], seal['actual'])
            seals.append(seal)
            self.post('/retirements', take_id=take['id'])
        silence, backing = self.publish([0]), self.publish([5])
        self.reopen()
        for seal in seals:
            self.get('/readbacks', status=404, run_id=seal['provenance']['run_id'])
            self.assertEqual(seal, self.get('/seals', seal_id=seal['id']))
        for request_id, seal, program in (('first-silence', seals[0], silence), ('second-five', seals[1], backing)):
            result = self.audition(seal, program, status=409)
            self.assertEqual([5], result['audition']['uncertain_positions'])
            self.assertIsNone(result['audition']['samples'])
            refused = self.post('/films', status=409, request_id=request_id, audition_id=result['audition']['id'])
            self.assertEqual('mix_undetermined', refused['error']['code'])
        self.assertEqual([], self.get('/closeout', shift='evening')['entries'])
        eligible = self.audition(seals[0], backing)
        self.assertEqual([10], eligible['samples'])
        issued = self.post('/films', request_id='first-five', audition_id=eligible['id'])
        self.assertEqual([10], issued['film']['samples'])
        self.assertEqual([issued['receipt']], self.get('/closeout', shift='evening')['entries'])
        self.reopen()
        self.assertEqual(issued, self.get('/films', film_id=issued['film']['id']))

    def test_negative_meter_boundary(self):
        seal = self.sealed([-4], [-6], start=-2)
        self.assertEqual([-10], seal['meter'])
        refused = self.audition(seal, self.publish([0], start=-2), status=409)
        self.assertEqual([-2], refused['audition']['uncertain_positions'])
        fixed = self.audition(seal, self.publish([-5], start=-2))
        self.assertEqual([-10], fixed['samples'])

    def test_impossible_observation_does_not_freeze(self):
        run = self.send(self.publish([20]))['run']
        take = self.capture(run, [0])['take']
        refused = self.post('/seals', status=409, take_id=take['id'])
        self.assertEqual(('inconsistent_meter', 5), (refused['error']['code'], refused['error']['position']))
        self.assertEqual('open', self.get('/takes', take_id=take['id'])['take']['state'])
        self.assertEqual([20], self.get('/readbacks', run_id=run['id'])['samples'])
