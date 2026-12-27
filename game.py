"""A delivery has its own sequence even if it was illegal."""
import random

TEAMS = ['Mumbai', 'Bengaluru']
XI = [
    'A Desai,R Patil,K Shah,M Joshi,J Khan,P Gill,S Kale,T Raj,N Roy,V Nair,L Singh'.split(','),
    'S Rao,D Iyer,R Menon,H Jain,A Kumar,Y Das,R Gupta,A Bose,V Reddy,N Dev,S Ali'.split(',')
]
BUCKETS = ['0-5', '6-10', '11+']
OVERS = 5


def fresh():
    return dict(seq=0, cycle=1, innings=1, runs=0, wickets=0, legalBalls=0,
                overRuns=0, deliveries=0, strike=0, partner=1, first=None, result=None)


def target(s):
    inn, game = s['innings'], s['cycle']
    if s['result']:
        game, inn, over = game + 1, 1, 1
    elif s.get('change'):
        inn, over = 2, 1
    else:
        over = s['legalBalls']//6 + 1 + int(s['deliveries'] > 0)
        if over > OVERS:
            over = 1
            if inn == 1:
                inn = 2
            else:
                game, inn = game + 1, 1
    return dict(cycle=game, innings=inn, over=over)


def points(pick, runs):
    actual = 0 if runs <= 5 else 1 if runs <= 10 else 2
    return [10, 3, 0][abs(BUCKETS.index(pick) - actual)]


def draw():
    return random.choices(['0','1','2','3','4','6','W','Wd','Nb'],
                          [24, 32, 11, 1, 13, 6, 6, 5, 2])[0]


def play(previous, code):
    s = previous.copy()
    if s['result']:
        s = dict(fresh(), cycle=s['cycle']+1, seq=s['seq'])
    elif s.get('change'):
        s = dict(fresh(), cycle=s['cycle'], innings=2, first=s['runs'], seq=s['seq'])
    n = s['innings']-1
    over = s['legalBalls']//6 + 1
    batter = XI[n][s['strike']]
    bowler = XI[1-n][-over]
    legal, wicket = code not in ('Wd','Nb'), code == 'W'
    bat = int(code) if code.isdigit() else 0
    extra = int(not legal)
    s['seq'] += 1
    s['runs'] += bat + extra
    s['overRuns'] += bat + extra
    s['deliveries'] += 1
    s['legalBalls'] += int(legal)
    s['wickets'] += int(wicket)
    if wicket and s['wickets'] < 10:
        s['strike'] = s['wickets']+1
    if bat % 2:
        s['strike'], s['partner'] = s['partner'], s['strike']
    full = legal and s['legalBalls'] % 6 == 0
    end = (s['legalBalls'] == OVERS*6 or s['wickets'] == 10 or
           (n == 1 and s['runs'] > s['first']))
    if end:
        if n == 0:
            s['change'] = True
        else:
            diff = s['runs'] - s['first']
            s['result'] = ('Bengaluru win' if diff > 0 else 'Mumbai win' if diff < 0 else 'Match tied')
    total = s['overRuns']
    if full:
        s['partner'], s['strike'] = s['strike'], s['partner']
        s['overRuns'] = s['deliveries'] = 0
    balls = s['legalBalls']
    event = dict(type='ball', matchId='demo', seq=s['seq'], cycle=s['cycle'],
                 innings=n+1, team=TEAMS[n], over=over, code=code, batter=batter,
                 bowler=bowler, batRuns=bat, extras=extra, runs=bat+extra,
                 isLegal=legal, isWicket=wicket, totalRuns=s['runs'],
                 wickets=s['wickets'], legalBalls=balls, overs=f'{balls//6}.{balls%6}',
                 runRate=round(6*s['runs']/balls,2) if balls else 0,
                 nextPrediction=target(s), overEnded=full or end, inningsEnded=end,
                 overRuns=total, first=s['first'], result=s['result'])
    return s, event
