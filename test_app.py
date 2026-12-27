import os
import unittest
import asyncio
from unittest.mock import patch
os.environ['DB_PATH']=':memory:'
os.environ['OLLAMA_MODEL']=''
from fastapi.testclient import TestClient
import app
import ai
from game import BUCKETS, play, fresh, points, target

class Rules(unittest.TestCase):
    def test_extra_wicket(self):
        s = fresh()
        for c in ['Wd','1','4','0','Nb','W','2','1']:
            s,b = play(s,c)
        self.assertEqual((s['seq'],s['runs'],s['wickets'],b['overs'],b['runRate']), (8,10,1,'1.0',10))
        self.assertEqual(target(s)['over'],2)
        s,b = play(s,'Wd')
        self.assertEqual(target(s)['over'],3)
        self.assertEqual(b['overs'],'1.0')

    def test_buckets(self):
        for pick,expected in zip(BUCKETS,[[10,10,3,3,0],[3,3,10,10,3],[0,0,3,3,10]]):
            self.assertEqual([points(pick,r) for r in [0,5,6,10,11]],expected)

    def test_rollover(self):
        s=fresh()
        for _ in range(30):
            s,b=play(s,'0')
        self.assertTrue(b['inningsEnded'])
        s,b=play(s,'Wd')
        self.assertEqual(b['result'],'Bengaluru win')
        s,b=play(s,'1')
        self.assertEqual((s['seq'],s['cycle'],s['innings'],s['runs']),(32,2,1,1))
        for _ in range(10):
            s,b=play(s,'W')
        self.assertTrue(b['inningsEnded'])

    def test_ai_guards(self):
        self.assertTrue(ai.blocked('you idiot'))
        self.assertEqual(asyncio.run(ai.intent('Who is the top scorer?')),'top')
        self.assertEqual(asyncio.run(ai.intent('Who will win tomorrow?')),'unknown')


class API(unittest.TestCase):
    def test_contract(self):
        prefix='/api/matches/demo/'
        with patch('app.draw',return_value='1'), patch('app.ticker',lambda:asyncio.sleep(3600)), TestClient(app.app) as c:
            self.assertEqual(c.get('/api/health').json(),{'status':'ok'})
            self.assertEqual(c.get('/api/matches').json()['matches'][0]['id'],'demo')
            self.assertEqual(c.get(prefix+'balls?since=1').json(),{'balls':[]})
            self.assertEqual(c.post(prefix+'simulate').status_code,401)
            data={'email':'fan@example.test','password':'example-only-87','name':'Fan','role':'admin'}
            signup=c.post('/api/auth/signup',json=data).json()
            self.assertEqual(signup['user']['role'],'fan')
            self.assertNotIn('digest',signup['user'])
            self.assertEqual(c.post('/api/auth/signup',json=data).status_code,409)
            login=c.post('/api/auth/login',json=data).json()
            c.headers.update({'Authorization':'Bearer '+login['token']})
            self.assertEqual(c.post(prefix+'simulate').status_code,403)
            self.assertIn('1 run',c.post(prefix+'ask',json={'question':'who is the top scorer?'}).json()['answer'])
            self.assertIn('only',c.post(prefix+'ask',json={'question':'Weather tomorrow?'}).json()['answer'])
            pick={'innings':1,'over':2,'bucket':'6-10'}
            self.assertEqual(c.post(prefix+'predictions',json=pick).status_code,200)
            self.assertEqual(c.post(prefix+'predictions',json=pick).status_code,409)
            with c.websocket_connect('/ws?matchId=demo&since=0') as ws:
                self.assertEqual(ws.receive_json()['seq'],1)
                for _ in range(5):
                    self.assertEqual(c.post(prefix+'chat',json={'text':'Great game'}).status_code,200)
                    self.assertEqual(ws.receive_json()['type'],'chat')
                self.assertEqual(c.post(prefix+'chat',json={'text':'Sixth'}).status_code,429)
                self.close_feed(c,ws)
            app.windows.clear()
            self.assertEqual(c.post(prefix+'chat',json={'text':'you idiot'}).status_code,422)
            with patch.object(ai,'MODEL','test'),patch.object(ai,'moderate',return_value='block'):
                self.assertEqual(c.post(prefix+'chat',json={'text':'blocked by model'}).status_code,422)
            with patch.object(ai,'MODEL','test'),patch.object(ai,'moderate',side_effect=TimeoutError):
                self.assertEqual(c.post(prefix+'chat',json={'text':'no leak'}).status_code,503)
            self.assertEqual(len(c.get(prefix+'chat').json()['messages']),5)
            c.portal.call(self.promote)
            for _ in range(11):
                self.assertEqual(c.post(prefix+'simulate').status_code,200)
            self.assertEqual(c.get(prefix+'leaderboard').json()['leaderboard'][0]['points'],10)
            self.assertEqual(c.post(prefix+'predictions',json=pick).status_code,409)
            with c.websocket_connect('/ws?matchId=demo&since=9') as ws:
                c.post(prefix+'simulate')
                self.assertEqual([ws.receive_json()['seq'] for _ in range(4)],[10,11,12,13])
                self.close_feed(c,ws)
            self.assertEqual([x['seq'] for x in c.get(prefix+'balls?since=9').json()['balls']],[10,11,12,13])
            c.post('/api/auth/logout')
            self.assertEqual(c.post(prefix+'simulate').status_code,401)

    def close_feed(self,c,ws):
        # Exercise the public read-only socket and let the server finish cleanup
        # before TestClient cancels its background context.
        ws.send_text('unsupported')
        self.assertEqual(ws.receive()['code'],1008)
        c.portal.call(self.wait_for_cleanup)

    @staticmethod
    async def wait_for_cleanup():
        for _ in range(100):
            if not app.clients:
                await asyncio.sleep(.01)
                return
            await asyncio.sleep(.01)
        raise AssertionError('socket leaked')

    @staticmethod
    async def promote():
        with app.db:
            app.db.execute("UPDATE users SET role='admin' WHERE id=1")
