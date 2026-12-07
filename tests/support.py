import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from release.closeout import running_workshop


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory(prefix='workshop-test-'))
        self.database = Path(directory) / 'workshop.sqlite'
        self.server = self.enterContext(ExitStack())
        self.reopen()

    def reopen(self):
        self.server.close()
        self.base = self.server.enter_context(running_workshop(self.database))

    def request(self, method, endpoint, body=None, *, status=200, **query):
        url = self.base + endpoint
        if query:
            url += '?' + urlencode(query)
        data = None if body is None else json.dumps(body).encode('utf-8')
        try:
            response = urlopen(Request(url, data=data, method=method,
                                      headers={'Content-Type': 'application/json'}), timeout=5)
        except HTTPError as error:
            response = error
        with response:
            result = json.load(response)
            self.assertEqual(response.code, status, result)
            return result

    def post(self, endpoint, status=200, **body):
        return self.request('POST', endpoint, body, status=status)

    def patch(self, endpoint, status=200, **body):
        return self.request('PATCH', endpoint, body, status=status)

    def get(self, endpoint, status=200, **query):
        return self.request('GET', endpoint, status=status, **query)

    def publish(self, samples, *, start=5, name='底声'):
        draft = self.post('/drafts', name=name, start=start, samples=samples)
        span = {'start': start, 'stop': start + len(samples)}
        preview = self.post('/previews', draft_id=draft['id'], **span)
        return self.post('/programs', draft_id=draft['id'], revision=preview['revision'], **span)

    def send(self, program, *, effective=0, station=None, start=None, stop=None):
        if station is None:
            station = self.post('/stations', shift='evening', position='台一')['id']
        return self.post('/runs', program_id=program['id'], station_id=station,
                         start=program['start'] if start is None else start,
                         stop=program['stop'] if stop is None else stop, effective_offset=effective)

    def capture(self, run, meter, *, start=None, stop=None, sample_start=None):
        start = run['start'] if start is None else start
        stop = run['stop'] if stop is None else stop
        return self.post('/takes', run_id=run['id'], start=start, stop=stop,
                         sample_start=start if sample_start is None else sample_start, samples=meter)

    def sealed(self, bed, voice, *, start=5, effective=0):
        program = self.publish(bed, start=start)
        run = self.send(program, effective=effective)['run']
        meter = self.post('/meter-simulations', run_id=run['id'], start=start, voice=voice)['samples']
        take = self.capture(run, meter)['take']
        return self.post('/seals', take_id=take['id'])

    def audition(self, seal, program, *, status=200, start=None, stop=None):
        return self.post('/auditions', status=status, seal_id=seal['id'], program_id=program['id'],
                         start=seal['start'] if start is None else start,
                         stop=seal['stop'] if stop is None else stop)


def scenario(case_id, inputs, expected, actual, downstream_expected, downstream_actual, code_paths, oracle):
    print('POINTWISE_SCENARIO ' + json.dumps({
        'case_id': case_id, 'input': inputs, 'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': code_paths, 'oracle': oracle,
    }, ensure_ascii=False))
