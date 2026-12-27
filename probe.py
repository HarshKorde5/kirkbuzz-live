"""Usage: python probe.py http://localhost:8000 [clients] [balls]. Test your own host only."""
import asyncio
import json
import sys
import time
import math

import httpx
from websockets.asyncio.client import connect

url = sys.argv[1].rstrip('/')
n = int(sys.argv[2]) if len(sys.argv)>2 else 50
count = int(sys.argv[3]) if len(sys.argv)>3 else 30
now = lambda: time.time()*1000


async def main():
    async with httpx.AsyncClient(base_url=url,timeout=20,trust_env=False) as api:
        async def calibrate():
            samples = []
            for _ in range(8):
                start = now()
                t = (await api.get('/api/time')).json()['ms']
                end = now()
                samples.append(((end-start)/2,t-(end+start)/2))
            return min(samples)
        err,offset = await calibrate()
        async def latest():
            return (await api.get('/api/matches')).json()['matches'][0]['lastSeq']
        start = await latest()
        wsurl = url.replace('http','ws',1)+'/ws?matchId=demo&since='
        sockets = await asyncio.gather(*(connect(wsurl+str(start)) for _ in range(n)))
        base = await latest()
        print('Connected',n,'clients. Measuring from',base+1,flush=True)
        async def watch(ws,initial,end):
            result = []
            last = initial
            while last < end:
                raw = await asyncio.wait_for(ws.recv(),12)
                stamp = now()
                b = json.loads(raw)
                if b['type']!='ball':
                    continue
                assert b['seq']==last+1, (last,b['seq'])
                last = b['seq']
                if last>base:
                    result.append((last,stamp+offset-b['recordedAtMs']))
            return result
        results = await asyncio.gather(*(watch(ws,start,base+count) for ws in sockets))
        await asyncio.gather(*(ws.close() for ws in sockets))
        truth = (await api.get('/api/matches/demo/balls?since='+str(base))).json()['balls'][:count]
        seqs = [b['seq'] for b in truth]
        assert seqs==list(range(base+1,base+count+1))
        assert all([r[0] for r in rows]==seqs for rows in results)
        stamps = [b['recordedAtMs'] for b in truth]
        gap = max((b-a for a,b in zip(stamps,stamps[1:])),default=0)
        times = sorted(t for row in results for _,t in row)
        err2,offset2 = await calibrate()
        bound = max(err,err2)+abs(offset2-offset)+1
        print('Verified',len(times),'ordered receipts. Max source gap',gap,'ms.')
        print('Latency ms p50/p95/p99/max:',*[round(times[math.ceil(p*len(times))-1],2) for p in [.5,.95,.99,1]])
        print('Clock uncertainty estimate +/-',round(bound,2),'ms')
        async with connect(wsurl+str(base)) as ws:
            replay = await watch(ws,base,base+count+1)
            assert [s for s,_ in replay]==seqs+[seqs[-1]+1]
        print('Replay and subsequent live ball verified.')
        assert gap<=3000 and times[-1]+bound<1000 and times[0]>=-bound, 'Check clock, latency and cadence'

asyncio.run(main())
