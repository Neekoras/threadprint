"""Threadprint: read one T3 Code database locally. Requires Python 3.9+."""
import argparse
import datetime as dt
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import zipfile
from collections import Counter, defaultdict

VOCAB = set('''actually add again all also always amazing another anyway app awesome back better big broken build button can change check clean code commit cool copy could crazy create css cute damn deploy design did different do done edit everything exactly explain fast feature file find first fix flow font fun get give go good great help hey how idea image improve instead interface just keep know last layout let lets like literally little look love make maybe merge mobile model more move much need new next nice now ok okay old one open option orchestrate page perfect plan please pretty project prompt push really redo remove research review right run same see send server should show simple site small something start still stop stuff sure super test text thing think thread time try ui use very wait want way website what why work working would wrong yeah yes yet yo you'''.split())
PHRASES = ['keep going', 'make it', 'can you', 'i want', 'i think', 'go ahead', 'for fun', 'looks good', 'fix it', 'try again', 'one more', 'do it', 'what if', 'how do', 'lets go']

VOCAB.difference_update('you do all can what how did could get is one see would why should way more very now need give let use go'.split())

# Never echo arbitrary provider aliases. Add exact public identifiers here.
PUBLIC_MODELS = set('''
gpt-4o gpt-4.1 gpt-5 gpt-5-mini gpt-5-codex gpt-5.1 gpt-5.1-codex gpt-5.1-codex-max
gpt-5.2 gpt-5.2-codex gpt-5.3-codex gpt-5.3-codex-spark gpt-5.4 gpt-5.4-mini gpt-5.5
gpt-6 gpt-6.1 gpt-6.2 gpt-6.2-sol gpt-6.2-astra gpt-6.3-astra o1 o3 o4-mini
claude-opus-4-1 claude-opus-4-5 claude-opus-4-6 claude-opus-4-7 claude-opus-4-8
claude-opus-5 claude-opus-5-5 claude-fable-5 claude-fable-5-2 claude-sonnet-4
claude-sonnet-4-5 claude-sonnet-4-6 claude-sonnet-5 claude-haiku-4-5 sonnet opus haiku
gemini-2.5-pro gemini-2.5-flash gemini-3-pro-preview gemini-3-flash-preview gemini-3.1-pro-preview
grok-code-fast-1 deepseek-v3.2 deepseek-v4-pro kimi-k2.5 glm-5 qwen3-coder
'''.split())

def public_model(model):
    label = model.rsplit('/', 1)[-1].lower()
    return label if label in PUBLIC_MODELS and len(label) <= 42 else 'Custom model'

def words(text):
    # Preserve a boundary so words on opposite sides cannot form a phrase.
    # Prefer omitting the tail after an unmatched code delimiter to counting a paste.
    # Block fences close only on their own line. Embedded delimiters in code
    # (for example a printed Markdown example) must not expose the rest of it.
    prose, fence, opening = [], None, None
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = None
            continue
        block = re.match(r'`{3,}|~{3,}', stripped)
        if not opening and block and block.group() not in stripped[block.end():]:
            fence = block.group()
            prose.append(' _ ')
            continue
        start = 0
        for match in re.finditer(r'`+|~{3,}', line):
            mark = match.group()
            if opening is None:
                prose.extend([line[start:match.start()], ' _ '])
                opening = mark
            elif mark == opening:
                opening = None
                start = match.end()
        if opening is None:
            prose.append(line[start:])
    text = ' '.join('_' if re.search(r'[:/@_=\\.]\S*\w', w) else w
                    for w in ''.join(prose).split())
    return re.findall(r"[\w'-]+", text.lower().replace("'", '').replace('’', ''))

def date(value, zone):
    return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(zone)

def prompt_stats(counts, timeline, created_by_user, projects, terms):
    by_day, by_project, after_dark = defaultdict(set), Counter(), Counter()
    for tid, events in timeline.items():
        events.sort(key=lambda e: e[0].timestamp())
        counts['marathon'] = max(counts['marathon'], len(events))
        counts['oneOff'] += tid in created_by_user and len(events) == 1
        if projects.get(tid) is not None:
            by_project[projects[tid]] += len(events)
        stamps = Counter(t.timestamp() for t, _, _ in events)
        channels = set()
        for t, source, size in events:
            channels.add(source)
            by_day[t.date()].add(source)
            if t.hour < 5:
                after_dark[t.date()] += 1
        counts['dualThreads'] += {'mobile','web'} <= channels
        if 0 < events[0][2] <= 10 and tid in created_by_user and stamps[events[0][0].timestamp()] == 1:
            counts['scope'] = max(counts['scope'],len(events)-1)
        for (a, first, _), (b, second, _) in zip(events,events[1:]):
            gap = b.timestamp() - a.timestamp()
            counts['gap'] = max(counts['gap'], (b.date()-a.date()).days)
            if (0 < gap <= 300 and {first,second} == {'web','mobile'}
                    and stamps[a.timestamp()] == stamps[b.timestamp()] == 1):
                counts['relays'] += 1
    counts['promptThreads'] = len(timeline)
    counts['mixedDays'] = sum({'mobile','web'} <= v for v in by_day.values())
    counts['night'] = max(after_dark.values(),default=0)
    counts['projectPrompts'] = sum(by_project.values())
    counts['promptProjects'] = len(by_project)
    counts['home'] = max(by_project.values(),default=0)
    if terms:
        counts['just'] = terms['just']
        counts['please'] = terms['please']
        counts['thanks'] = terms['thanks'] + terms['thank']
        counts['corrections'] = sum(terms[k] for k in ['no','actually','wait','instead'])


class EmptyHistoryError(ValueError):
    pass


def collect(db, year, zone, with_words):
    db.execute('PRAGMA query_only=ON')
    db.execute('BEGIN')
    v2 = db.execute("select 1 from sqlite_master where name='orchestration_v2_projection_runs'").fetchone()
    prefix = 'orchestration_v2_projection_' if v2 else 'projection_'
    def rows(query):
        return db.execute(query.replace('#', prefix))
    def inside(stamp):
        return bool(stamp and date(stamp, zone).year == year)
    counts = Counter()
    days, hours, models, terms, pairs, sources = (Counter() for _ in range(6))
    eras = defaultdict(Counter)
    activity, families = defaultdict(set), Counter()
    active_projects, threads, user_runs, previous = set(), {}, set(), {}
    subagents, personal, delegated = set(), Counter(), Counter()
    prompt_times = []
    created_by_user, parents, agent_year = set(), {}, set()
    timeline, model_history = defaultdict(list), defaultdict(list)
    run_counts, outcomes = Counter(), defaultdict(list)
    if v2:
        query = '''select thread_id, project_id, created_at, json_extract(payload_json,'$.settledOverride'),
        json_extract(payload_json,'$.lineage.relationshipToParent'),json_extract(payload_json,'$.lineage.parentThreadId'),
        json_extract(payload_json,'$.createdBy'),archived_at, json_extract(payload_json,'$.pinnedAt'),
        json_extract(payload_json,'$.worktreePath') is not null from #threads where deleted_at is null'''
    else:
        query = 'select thread_id,project_id,created_at,settled_override,null,null,null,archived_at,pinned_at,worktree_path is not null from #threads where deleted_at is null'
    for tid, project, created, settled, relation, parent, author, archived, pinned, worktree in rows(query):
        threads[tid] = project
        if relation == 'subagent':
            subagents.add(tid)
            if parent:
                parents[tid] = parent
        if not inside(created):
            continue
        counts['created'] += 1
        counts['settled'] += settled == 'settled'
        counts['started'] += author == 'user'
        if author == 'user':
            created_by_user.add(tid)
        counts['forks'] += relation == 'fork'
        counts['archived'] += bool(archived)
        counts['pinned'] += bool(pinned)
        counts['worktrees'] += worktree
        if relation == 'subagent':
            counts['agents'] += 1
            agent_year.add(tid)
    if v2:
        text_expr = "json_extract(payload_json,'$.text')" if with_words else 'null'
        for tid, stamp, rid, source, text in rows(f'''select thread_id,created_at,run_id,json_extract(payload_json,'$.creationSource'),{text_expr}
          from #messages where role='user' and json_extract(payload_json,'$.createdBy')='user' and streaming=0'''):
            if tid not in threads:
                continue
            # A request can cross midnight after its originating prompt.
            if rid:
                user_runs.add((tid, rid))
            if not inside(stamp):
                continue
            counts['prompts'] += 1
            local = date(stamp, zone)
            prompt_times.append(local.timestamp())
            day = local.date().isoformat()
            days[day] += 1
            hours[local.hour] += 1
            activity[tid].add(day)
            sources[source if source in ('mobile','web') else 'other'] += 1
            size = 0
            if isinstance(text,str) and text:
                tokens = words(text)
                size = sum(w!='_' for w in tokens)
                if size:
                    counts['short'] += size <= 3
                    counts['longest'] = max(counts['longest'], size)
                terms.update(w for w in tokens if w in VOCAB or w in {'no','thanks','thank'})
                pairs.update(p for p in map(' '.join, zip(tokens,tokens[1:])) if p in PHRASES)
            timeline[tid].append((local,source,size))
        prompt_stats(counts,timeline,created_by_user,threads,terms)
        runs = rows("select run_id,thread_id,status,requested_at,started,completed_at,model from (select *,json_extract(payload_json,'$.startedAt') started,json_extract(payload_json,'$.modelSelection.model') model from #runs) order by requested_at,run_id")
    else:
        runs = rows('select turn_id,thread_id,state,requested_at,started_at,completed_at,null from #turns order by requested_at')
    ids, edges = set(), []
    for rid, tid, status, stamp, start, end, model in runs:
        if tid not in threads or not inside(stamp):
            continue
        ids.add(rid)
        counts['runs'] += 1
        run_counts[tid] += 1
        outcomes[tid].append((date(stamp,zone).timestamp(),1,status=='completed'))
        if status in ('failed','error') and end:
            outcomes[tid].append((date(end,zone).timestamp(),0,False))
        if status in ('completed','interrupted','failed','cancelled','error'):
            counts['failed' if status == 'error' else status] += 1
        if threads[tid] is not None:
            active_projects.add(threads[tid])
        if tid in subagents:
            counts['delegatedRuns'] += 1
        elif (tid, rid) in user_runs:
            counts['personalRuns'] += 1
        local = date(stamp, zone)
        if not v2:
            day = local.date().isoformat()
            days[day] += 1
            hours[local.hour] += 1
            activity[tid].add(day)
        if start and end:
            a,b = date(start,zone).timestamp(),date(end,zone).timestamp()
            if b>a:
                edges.extend([(a,1),(b,-1)])
                counts['runSeconds'] += int(b-a)
                counts['longRun'] = max(counts['longRun'],int(b-a))
        if model and isinstance(model,str):
            label = public_model(model)
            models[label] += 1
            eras[local.month][label] += 1
            if tid in subagents:
                delegated[label] += 1
            elif (tid, rid) in user_runs:
                personal[label] += 1
                model_history[label].append(local.date())
                counts['switches'] += tid in previous and previous[tid] != model
                previous[tid] = model
    if not counts['runs'] and not counts['created'] and not days:
        raise EmptyHistoryError('empty')
    for events in outcomes.values():
        pending = False
        for _, request, success in sorted(events):
            counts['recoveries'] += bool(pending and request and success)
            pending = not request
    if v2:
        # Count descendant runs once per ancestor. Ignore incomplete or cyclic parent links.
        descendants = Counter()
        for child in subagents:
            cursor,seen = child,{child}
            while cursor in subagents:
                cursor = parents.get(cursor)
                if cursor in seen or cursor not in threads:
                    break
                seen.add(cursor)
            else:
                for ancestor in seen-{child}:
                    descendants[ancestor] += run_counts[child]
                if child in agent_year:
                    families[parents[child]] += 1
                    counts['depth'] = max(counts['depth'],len(seen)-1)
        counts['family'] = max(families.values(), default=0)
        counts['rabbit'] = max(descendants.values(),default=0)
        if model_history:
            latest = max(max(v) for v in model_history.values())
            counts['breakup'] = max(((latest-max(v)).days for k,v in model_history.items()
                                     if k!='Custom model' and len(v)>=10 and len(set(v))>=3),default=0)
        categories = {'command_execution':'commands','file_change':'edits','web_search':'searches','compaction':'compactions'}
        if db.execute("select 1 from sqlite_master where name='orchestration_v2_projection_turn_items'").fetchone():
            for kind, rid in rows("select type,run_id from #turn_items where type in ('command_execution','file_change','web_search','compaction')"):
                if rid in ids:
                    counts[categories[kind]] += 1
        prompt_times.sort()
        for period,key in [(60,'minute'),(600,'ten'),(3600,'burst')]:
            left = 0
            for right, stamp in enumerate(prompt_times):
                while stamp - prompt_times[left] >= period:
                    left += 1
                counts[key] = max(counts[key], right-left+1)
        for rid, raw in rows('''select a.run_id,json_extract(t.payload_json,'$.turnTokenUsage') from #provider_turns t
           join #run_attempts a on a.attempt_id=t.run_attempt_id and t.node_id=a.root_node_id'''):
            if rid not in ids:
                continue
            counts['turns'] += 1
            u = json.loads(raw) if isinstance(raw,str) and raw.startswith('{') else {}
            if u.get('usageStatus') == 'complete' and u.get('usageScope') == 'main_agent' and all(isinstance(u.get(k),int) for k in ['inputTokens','outputTokens']):
                counts['covered'] += 1
                counts['input'] += u['inputTokens']
                counts['output'] += u['outputTokens']
                counts['cached'] += u.get('cachedInputTokens') or 0
    concurrent = streak = 0
    last = None
    for _, delta in sorted(edges):
        concurrent += delta
        counts['peak'] = max(counts['peak'], concurrent)
    for day in sorted(days):
        current = dt.date.fromisoformat(day)
        streak = streak+1 if last and (current-last).days == 1 else 1
        counts['streak'] = max(counts['streak'],streak)
        last = current
    counts['projects'] = len(active_projects)
    counts['comeback'] = max(map(len, activity.values()),default=0)
    counts['mobile'] = sources['mobile']
    return dict(schema='threadprint/1',year=year,legacy=not v2,counts=dict(counts),days=dict(days),
                hours=[hours[i] for i in range(24)],models=models.most_common(24),
                personal=personal.most_common(5),delegated=delegated.most_common(5),
                months=[[m,eras[m].most_common(1)[0][0]] for m in sorted(eras)],
                words=[[w,n] for w,n in terms.most_common(12) if n>=3],
                phrases=[[p,n] for p,n in pairs.most_common(5) if n>=2])

def open_private(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    return os.fdopen(fd, 'wb')


def write_outputs(outputs, story, archive):
    if not archive:
        for path, content in outputs.items():
            with open_private(path) as file:
                file.write(content)
        return

    # Stage all files on the destination filesystem. Publish complete files only;
    # a competing export can claim a name even after the initial existence check.
    with tempfile.TemporaryDirectory(prefix='.threadprint-', dir=archive.parent) as tmp:
        staging = Path(tmp)
        for path, content in outputs.items():
            with open_private(staging / path.name) as file:
                file.write(content)
        staged_zip = staging / archive.name
        with open_private(staged_zip) as file:
            with zipfile.ZipFile(file, 'w') as package:
                # Use fixed ZIP metadata so identical recaps have identical bytes.
                member = zipfile.ZipInfo(story.name)
                member.create_system = 3  # Unix permissions, independent of build host
                member.external_attr = 0o600 << 16
                package.writestr(member, outputs[story])
        with zipfile.ZipFile(staged_zip) as package:
            if (package.namelist() != [story.name] or package.testzip() is not None
                    or package.read(story.name) != (staging / story.name).read_bytes()):
                raise zipfile.BadZipFile('Story verification failed')
        for path in outputs:
            os.link(staging / path.name, path)
        os.link(staged_zip, archive)


# ZIP releases pair the exporter with its tested standalone player. Update this
# with `sha256sum site/index.html` on LF source when changing that player.
PLAYER_SHA256 = '83131e258eb71b543390d41e8a3d38f717a925464de71f0deba0041d606217b6'


class PlayerMarkup(HTMLParser):
    """Check standalone controls in actual markup, not comments or JS strings."""

    def __init__(self):
        super().__init__()
        self.elements = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            self.elements.setdefault(attrs['id'], (tag, attrs))

    def supports(self, player):
        # These three decorations are created dynamically during playback.
        required = set(re.findall(r'\$\("([\w-]+)"\)', player)) - {'record', 'wave', 'beat'}
        if not required.issubset(self.elements):
            return False
        if 'prepare(local);' not in player:
            return 'if (local) start(local);' in player  # Legacy direct-start player.
        # Check the actual transition inside prepare, not the onclose cleanup
        # that assigns onclick = null. This is a structural check for edited HTML.
        setup = player.partition('function prepare(d) {')[2]
        setup, show, _ = setup.partition('$("ready").showModal();')
        if not show or not re.search(
                r'(?m)^\s*\$\("playPrivate"\)\.onclick\s*=\s*\(\)\s*=>\s*\{\s*'
                r'\$\("ready"\)\.close\(\);\s*try\s*\{\s*start\(d\);', setup):
            return False
        for name, expected in [('ready', 'dialog'), ('playPrivate', 'button'), ('cancelPrivate', 'button')]:
            tag, attrs = self.elements.get(name, (None, {}))
            if tag != expected or {'disabled', 'hidden', 'inert'}.intersection(attrs):
                return False
        return True


def main():
    p = argparse.ArgumentParser(description=__doc__)
    try:
        export(p)
    except KeyboardInterrupt:
        p.exit(130, 'Export interrupted. The output set may be incomplete. '
               'Retry with a fresh filename using --out NAME.json.\n')


def export(p):
    p.add_argument('--year',type=int,default=dt.datetime.now().year)
    p.add_argument('--db',type=Path)
    p.add_argument('--words',action='store_true',help='Count repeated words from a fixed vocabulary in your own prompts')
    p.add_argument('--timezone',help='Example: America/New_York. Default: system local time')
    p.add_argument('--out',type=Path,default=Path('threadprint.json'))
    p.add_argument('--story',type=Path,help='Also create a private offline HTML using the downloaded Threadprint index.html')
    p.add_argument('--zip',action='store_true',help='With --story, also create a private ZIP containing only the story HTML')
    a = p.parse_args()
    if not 2020 <= a.year < 2100:
        p.error('Choose a --year from 2020 through 2099 for Threadprint.')
    if a.zip and not a.story:
        p.error('--zip requires --story index.html.')
    try:
        story = a.out.with_suffix('.html') if a.story else None
        archive = a.out.with_suffix('.zip') if a.zip else None
    except ValueError:
        p.error('Use a filename with --out NAME.json.')
    if a.out in (story, archive):
        p.error('Use a .json output filename with --out NAME.json.')
    if archive and any(char in story.name for char in '\\:'):
        p.error('Use an --out filename without backslashes or colons for a portable ZIP.')
    if any(os.path.lexists(f) for f in (a.out, story, archive) if f is not None):
        p.error('Output exists. Retry with a fresh filename using --out NAME.json.')
    if story:
        try:
            # Universal newlines and utf-8-sig also accept Windows text copies.
            template = a.story.read_text(encoding='utf-8-sig')
        except (OSError, UnicodeError):
            p.error('Could not read the story template. Check --story points to a readable '
                    'original Threadprint index.html. No files were written.')
        marker = re.compile(r'(<script id="local" type="application/json">)\s*null\s*(</script>)')
        if len(marker.findall(template)) != 1:
            p.error('Use the original Threadprint HTML, not a personal recap.')
        # A ZIP CRC alone cannot tell whether the source was already broken.
        # Keep the original --story path available for older or edited players.
        if archive and hashlib.sha256(template.encode('utf-8')).hexdigest() != PLAYER_SHA256:
            p.error('Incomplete story template or version mismatch. Download wrapped.py and '
                    'index.html together again and retry. No files were written.')
        if not archive:
            # Edited and legacy players still need a complete startup sequence.
            player = template[marker.search(template).end():]
            markup = PlayerMarkup()
            markup.feed(template)
            markup.close()
            # Ignore footer annotations only outside the executable script.
            script, end, footer = player.partition('</script>')
            footer = re.sub(r'<!--.*?-->', '', footer, flags=re.S)
            if ('function start(' not in player or '$("local").textContent' not in player
                    or not markup.supports(player)
                    or not re.search(r'previewImage\(\);\s*}\);\s*(?:// End of Threadprint player\s+)?'
                                     r'</script>\s*</body>\s*</html>\s*\Z', script + end + footer)):
                p.error('Incomplete story template. Download the original index.html again '
                        'and retry. No files were written.')
    base = Path(os.getenv('T3_HOME', Path.home()/'.t3'))/'userdata'
    path = a.db or next((f for f in [base/'statev2.sqlite',base/'state.sqlite'] if f.is_file()),None)
    if not path:
        p.error('No T3 database found. Run on the T3 server, or supply --db PATH.')
    try:
        zone = None
        if a.timezone:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(a.timezone)
        db = sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)
        try:
            result = collect(db,a.year,zone,a.words)
        finally:
            db.close()
        data = json.dumps(result,allow_nan=False).replace('<',r'\u003c')
    except EmptyHistoryError:
        p.error('No T3 activity found for the selected year. Check --year and --timezone, '
                'or choose the correct database with --db PATH. No files were written.')
    except (sqlite3.Error,ValueError,KeyError,OSError,TypeError):
        p.error('Could not read usable T3 history. Check --db, the database version, '
                '--timezone and read permissions. No files were written.')

    outputs = {a.out:data.encode('utf-8')}
    if story:
        html = marker.sub(lambda m: m[1] + data + m[2], template)
        outputs[story] = html.encode('utf-8')
    try:
        write_outputs(outputs, story, archive)
    except FileExistsError:
        p.error('Output exists. The output set may be incomplete. '
                'Retry with a fresh filename using --out NAME.json.')
    except (EOFError, OSError, RuntimeError, ValueError, zipfile.BadZipFile):
        fallback = (' ZIP exports require hard links. If unavailable, retry in a fresh private '
                    'folder with --story and your other options, omitting --zip.') if archive else ''
        p.error('Could not write or verify the export. The output set may be incomplete. '
                'Check available space and choose a writable local folder, then retry '
                f'with a fresh --out NAME.json.{fallback}')
    if archive:
        print('Created your private HTML, JSON and ZIP. Unzip the ZIP and open the HTML locally.')
    elif story:
        print('Created your private HTML and JSON. Open the HTML locally.')
    else:
        print('Created your local JSON. Review it, then open it in Threadprint.')

if __name__ == '__main__':
    main()
