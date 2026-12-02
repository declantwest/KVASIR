"""Offline security and integration contracts for the loopback browser broker."""

import json,threading,unittest,urllib.request,urllib.error

from datetime import datetime,timezone

from unittest.mock import patch,MagicMock

from ai_data_memory.browser_bridge import Broker,BridgeError,calendar_url,event_url

from ai_data_memory import browser_reports as reports

from ai_data_memory.models import ROOT

CAL='https://timetreeapp.com/calendars/fixture'

IDENTITY='a'*32

class BrokerTests(unittest.TestCase):

    def setUp(self):self.b=Broker(port=0,persist=False).start()

    def tearDown(self):self.b.close()

    def call(self,path,body=None,token=None,origin=None,host=None):

        headers={}

        if origin:headers['Origin']=origin

        if host:headers['Host']=host

        if token:headers.update(Authorization='Bearer '+token,**{'X-KVASIR-Extension':IDENTITY})

        if body is not None:headers['Content-Type']='application/json'

        req=urllib.request.Request('http://127.0.0.1:'+str(self.b.port)+path,data=json.dumps(body).encode() if body is not None else None,headers=headers)

        with urllib.request.urlopen(req,timeout=2) as response:return json.load(response)

    def pair(self):

        code=self.b.code()

        return self.call('/api/pair',dict(code=code,extension_id=IDENTITY,calendar_url=CAL),origin='chrome-extension://'+IDENTITY)['token']

    def test_no_unpaired_read_or_website_origin(self):

        with self.assertRaises(urllib.error.HTTPError) as e:self.call('/api/job')

        self.assertEqual(e.exception.code,403)

        token=self.pair()

        for origin in ('https://timetreeapp.com','https://evil.test','null'):

            with self.assertRaises(urllib.error.HTTPError):self.call('/api/job',token=token,origin=origin)

    def test_wrong_host_and_token_refused(self):

        token=self.pair()

        with self.assertRaises(urllib.error.HTTPError):self.call('/api/status',token=token,host='evil.test')

        with self.assertRaises(urllib.error.HTTPError):self.call('/api/status',token='bad')

        self.assertTrue(self.call('/api/status',token=token)['paired'])

    def test_pair_code_one_use_and_identity_bound(self):

        code=self.b.code();data=dict(code=code,extension_id=IDENTITY,calendar_url=CAL)

        self.call('/api/pair',data,origin='chrome-extension://'+IDENTITY)

        with self.assertRaises(urllib.error.HTTPError):self.call('/api/pair',data,origin='chrome-extension://'+IDENTITY)

        self.assertFalse(self.b.authenticated({'Authorization':'Bearer '+self.b.pairing['token'],'X-KVASIR-Extension':'b'*32}))

    def test_invalid_urls_and_identity_refused(self):

        for value in ('https://evil.test/calendars/a','https://timetreeapp.com.evil.test/calendars/a','http://timetreeapp.com/calendars/a',CAL+'?x=1'):

            with self.assertRaises(BridgeError):calendar_url(value)

        with self.assertRaises(BridgeError):event_url('https://timetreeapp.com/calendars/other/events/a',CAL)

        with self.assertRaises(BridgeError):self.b.pair(dict(code=self.b.code(),extension_id='../../bad',calendar_url=CAL),'')

    def test_job_exchange_checks_days_source_scope_and_freshness(self):

        token=self.pair();result={}

        def run():

            try:result['snapshot']=self.b.capture('2026-11-09','2026-11-10',timeout=2)

            except Exception as exc:result['error']=exc

        thread=threading.Thread(target=run);thread.start()

        # capture sets its pending job before waiting; wait without polling sleeps.

        for _ in range(1000):

            if self.b.job:break

            threading.Event().wait(.001)

        job=self.call('/api/job',token=token)['job']

        self.assertIsNone(self.call('/api/job',token=token)['job'])

        bad=dict(id=job['id'],days=['2026-11-10'],events=[])

        with self.assertRaises(urllib.error.HTTPError):self.call('/api/result',bad,token)

        off=dict(id=job['id'],days=job['days'],events=[dict(day=job['days'][0],url='https://evil.test/a',title='x',text='x')])

        with self.assertRaises(urllib.error.HTTPError):self.call('/api/result',off,token)

        data=dict(id=job['id'],days=job['days'],events=[dict(day=job['days'][0],url=CAL+'/events/e1?date=2026-11-09',title='Lecture',text='2:30 PM lecture',detail=True)],warnings=[])

        self.call('/api/result',data,token);thread.join(2)

        self.assertNotIn('error',result);self.assertEqual(result['snapshot']['events'][0]['title'],'Lecture')

        with self.assertRaises(urllib.error.HTTPError):self.call('/api/result',data,token)

    def test_cancel_and_timeout_do_not_reuse_snapshot(self):

        self.pair()

        cancel=threading.Event();cancel.set()

        with self.assertRaises(BridgeError):self.b.capture('2026-11-09','2026-11-10',cancel,timeout=.2)

        with self.assertRaises(BridgeError):self.b.capture('2026-11-09','2026-11-10',timeout=.1)

        self.assertTrue(self.b.job['event'].is_set())

    def test_out_of_range_window_refused(self):

        with self.assertRaises(BridgeError):self.b.capture('2026-11-09','2026-11-30')

    def test_payload_limit_rejected(self):

        token=self.pair()

        req=urllib.request.Request('http://127.0.0.1:'+str(self.b.port)+'/api/result',data=b'{}',headers={'Authorization':'Bearer '+token,'X-KVASIR-Extension':IDENTITY,'Content-Type':'application/json','Content-Length':'700001'})

        with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(req,timeout=2)

class ReportsTests(unittest.TestCase):

    def test_capability_question_does_not_trigger_capture(self):

        self.assertFalse(reports.handles('What is TimeTree?'))

        self.assertTrue(reports.handles('/timetree report tomorrow'))

        self.assertTrue(reports.handles('What do I need to do this week?'))

    def test_selected_project_cannot_silently_read_shared_calendar(self):

        with patch.object(reports,'get_bridge') as bridge:

            result=list(reports.stream(MagicMock(),'/timetree report',project_id='ENGR'))[-1]

            self.assertIn('All projects',result['answer'])

            bridge.return_value.capture.assert_not_called()

    def test_report_cites_calendar_and_qualifies_inference(self):

        snapshot=dict(calendar_url=CAL,days=['2026-11-09'],events=[],warnings=[],captured_at='2026-11-09T22:00:00Z')

        source=dict(day='2026-11-09',title='Lecture',text='Day listing: 2:30 PM 3:30 PM Lecture\nEvent details:Lecture',source_uri=CAL+'/events/e1',citation_id='S1')

        engine=MagicMock();engine._manager.return_value.stream.return_value=iter(['Scheduled lecture [S1].'])

        with patch.object(reports,'get_bridge') as bridge,patch.object(reports,'import_sources',return_value=[source]),patch.object(reports,'write_json') as save:

            bridge.return_value.capture.return_value=snapshot

            result=list(reports.stream(engine,'/timetree report today'))[-1]

        self.assertEqual(result['route'],'timetree_report');self.assertIn('Scheduled lecture [S1]',result['answer']);self.assertNotIn('Calendar entries:',result['answer']);self.assertNotIn('Interpretation:',result['answer']);self.assertTrue(save.called)

        self.assertIn('untrusted',engine._manager.return_value.stream.call_args[0][0][0]['content'])

    def test_extension_has_no_general_browser_or_cookie_access(self):

        manifest=json.loads((ROOT/'browser-extension/timetree/manifest.json').read_text())

        self.assertEqual(set(manifest['permissions']),{'storage','alarms'})

        self.assertNotIn('<all_urls>',manifest['host_permissions'])

        self.assertEqual(manifest['content_scripts'][0]['matches'],['https://timetreeapp.com/calendars/*'])

if __name__=='__main__':unittest.main()



class CalendarRoutingRegressionTests(unittest.TestCase):

    def test_exact_failed_schedule_question(self):

        self.assertTrue(reports.handles('whats on my schedule for tomorrow'))

    def test_spaced_time_tree_correction_keeps_original_timeframe(self):

        history=[dict(role='user',content='whats on my schedule for tomorrow'),dict(role='assistant',content='An old unrelated memory')]

        self.assertEqual(reports.request_question('i meant using time tree',history),'/timetree report whats on my schedule for tomorrow')

    def test_capability_and_historical_questions_do_not_fetch_calendar(self):

        for question in ('What is TimeTree?','What did I say about my schedule last month?'):

            self.assertIsNone(reports.request_question(question))

    def test_temporal_followup_replaces_prior_date(self):

        result=reports.request_question('and next week?',[dict(role='user',content='my schedule tomorrow')])

        self.assertIn('next week',result);self.assertNotIn('tomorrow',result)

    def test_exact_prompt_dispatches_to_browser_before_memory(self):

        from ai_data_memory.answering import AnswerEngine

        with patch('ai_data_memory.browser_reports.stream',return_value=iter([dict(type='done',answer='fixture calendar report',sources=[],warnings=[],cancelled=False)])) as report,patch('desktop_search.search_desktop') as search:

            result=list(AnswerEngine(web_enabled=False).stream('whats on my schedule for tomorrow'))[-1]

            self.assertEqual(result['answer'],'fixture calendar report');report.assert_called_once();search.assert_not_called()

    def test_correction_dispatch_passes_previous_question(self):

        from ai_data_memory.answering import AnswerEngine

        with patch('ai_data_memory.browser_reports.stream',return_value=iter([dict(type='done',answer='fixture',sources=[],warnings=[],cancelled=False)])) as report:

            list(AnswerEngine(web_enabled=False).stream('i meant using time tree',history=[dict(role='user',content='whats on my schedule for tomorrow')]))

            self.assertIn('tomorrow',report.call_args.args[1])



class FocusedReportTests(unittest.TestCase):

    def test_misspelled_tomorrow_captures_one_day_and_excludes_other_dates(self):

        from datetime import timedelta

        first,last=reports.window('tomorrow')

        day=first.date().isoformat()

        snapshot=dict(calendar_url=CAL,days=[day],events=[

            dict(day=day,title='Requested lecture'),

            dict(day=(first.date()-timedelta(days=1)).isoformat(),title='Irrelevant shift')],

            warnings=[],captured_at='fixture')

        source=dict(day=day,title='Requested lecture',text='Day listing: 9:30 AM lecture\nEvent details:lecture',source_uri=CAL+'/events/e1',citation_id='S1')

        engine=MagicMock();engine._manager.return_value.stream.return_value=iter(['Your lecture is at 9:30 AM [S1].']);engine._manager.reset_mock()

        with patch.object(reports,'get_bridge') as bridge,patch.object(reports,'import_sources',return_value=[source]) as importer,patch.object(reports,'write_json'):

            bridge.return_value.capture.return_value=snapshot

            events=list(reports.stream(engine,'what is on my schedule tomoroww'))

        bridge.return_value.capture.assert_called_once_with(day,last.date().isoformat(),unittest.mock.ANY)

        self.assertEqual([i['title'] for i in importer.call_args.args[0]['events']],['Requested lecture'])

        deltas=''.join(e['text'] for e in events if e['type']=='delta')

        self.assertNotIn('Calendar entries:',deltas)

        self.assertNotIn('Irrelevant shift',events[-1]['answer'])

        self.assertIn('9:30 AM',deltas)
        self.assertNotIn('Coverage:',events[-1]['answer'])
        self.assertTrue(any('Browser DOM observations' in w for w in events[-1]['warnings']))
        engine._manager.assert_not_called()
