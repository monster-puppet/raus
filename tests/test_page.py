"""The files of the page fit together. A check without a browser: python tests/test_page.py

It needs nothing but Python. It ends with 0 if everything is right, with 1 if something is not,
and with 3 if it could not run here at all (there is no folder pi/page, or it may not be read).

It reads pi/page/ as text and looks for what breaks a page without any error on the Pi:
a module that is not there, a name that a module does not give, an element that no file makes,
an icon or a film that is missing, a link to another computer, a script inside the page.
"""
import os
import re
import sys

from helper import Checks
from sorter.timing import Timing
import where

ok = Checks()
PAGE = where.PAGE_FOLDER
SERVED = re.compile(r'^[a-z0-9_-]+\.(css|js)$')            # what the machine gives out under /page/


def read(name):
    with open(os.path.join(PAGE, name), encoding='utf-8') as f:
        return f.read()


if not os.path.isdir(PAGE):
    print('This check cannot run here: there is no folder', PAGE, flush=True)
    sys.exit(3)
try:
    files = sorted(os.listdir(PAGE))
    scripts = {name: read(name) for name in files if name.endswith('.js')}
    pages = {name: read(name) for name in ('index.html', 'connect.html', 'wifi.html')}
    sheet = read('style.css')
except FileNotFoundError as problem:                       # a page or the style sheet is missing: that is wrong
    ok('the three pages and the style sheet are there', False, str(problem))
    ok.end()
except OSError as problem:                                 # for example no right to read
    print('This check cannot run here:', problem, flush=True)
    sys.exit(3)
index = pages['index.html']
modules = sorted(name for name in scripts if name not in ('look.js',))      # look.js is a plain script, for the head of the page

# ---- names of the files
odd = [name for name in files if name.endswith(('.js', '.css')) and not SERVED.match(name)]
ok('every script and style sheet has a name that the machine gives out', not odd, odd)

# ---- the modules: what one imports, another one gives
IMPORT = re.compile(r"^import\s*\{([^}]*)\}\s*from\s*'\./([^']+)';", re.M)
EXPORT = re.compile(r'^export\s+(?:async\s+)?(?:function|const|let|class)\s+([A-Za-z_$][\w$]*)', re.M)
gives = {name: set(EXPORT.findall(text)) for name, text in scripts.items()}
needs = {name: {} for name in scripts}                     # module -> {other module: names}
missing = []
for name, text in scripts.items():
    for wanted, other in IMPORT.findall(text):
        wanted = [w.strip() for w in wanted.split(',') if w.strip()]
        needs[name][other] = wanted
        if other not in scripts:
            missing.append(f'{name} imports {other}, which is not there')
            continue
        missing += [f'{name} imports {w} from {other}, which does not give it' for w in wanted if w not in gives[other]]
    lines = [line for line in text.split('\n') if line.startswith('import ')]
    bad = [line for line in lines if not IMPORT.match(line)]
    if bad:
        missing.append(f'{name} has an import this check does not understand: {bad[0]}')
ok('every import finds its module and its name', not missing, missing)

unused = []
for name, others in needs.items():
    body = IMPORT.sub('', scripts[name]).replace('...', ' ')
    for other, wanted in others.items():
        unused += [f'{name}: {w} from {other}' for w in wanted if not re.search(r'(?<![\w$.])' + re.escape(w) + r'(?![\w$])', body)]
ok('nothing is imported and then not used', not unused, unused)


def reaches(start):
    """Every module that start needs, directly or through others."""
    seen = set()
    todo = [start]
    while todo:
        for other in needs.get(todo.pop(), {}):
            if other not in seen:
                seen.add(other)
                todo.append(other)
    return seen


circles = [name for name in modules if name in reaches(name)]
ok('no module needs itself through others', not circles, circles)
lost = [name for name in modules if name != 'app.js' and name not in reaches('app.js')]
ok('app.js reaches every module', not lost, lost)

# ---- index.html names exactly these files
asked = re.findall(r'(?:src|href)="(/page/[^"]*)"', index)
gone = [url for url in asked if not os.path.isfile(os.path.join(PAGE, url[6:]))]
ok('every /page/ address in index.html is a file', asked and not gone, gone)
ok('every /page/ address in index.html has a name that the machine gives out', all(SERVED.match(url[6:]) for url in asked))
loaded_early = sorted(re.findall(r'<link rel="modulepreload" href="/page/([^"]+)">', index))
ok('index.html fetches every module early, and nothing else', loaded_early == [m for m in modules if m != 'app.js'],
   f'{loaded_early} against {modules}')
ok('index.html starts app.js as a module, before the first picture', '<script type="module" src="/page/app.js" blocking="render"></script>' in index)
ok('index.html sets the colours with look.js before the style sheet', 0 < index.find('<script src="/page/look.js"></script>') < index.find('<link rel="stylesheet" href="/page/style.css">'))

# ---- no script inside index.html, so that the rule for phones can forbid scripts that come from elsewhere
inside = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>', index)
ok('index.html has no script inside', not inside, inside)
handlers = re.findall(r'<[^>]*\son[a-z]+\s*=[^>]*>', index)
ok('index.html has no handler written into a tag', not handlers, handlers[:3])
ok('index.html has no style sheet inside', '<style' not in index)
built = [name for name, text in scripts.items() if re.search(r'''<script|javascript:|\beval\(|new Function\(|['"`]\s*on[a-z]+\s*=''', text)]
ok('no script builds a script or a handler from text', not built, built)

# ---- nothing comes from another computer
elsewhere = []
for name, text in {**pages, **scripts, 'style.css': sheet}.items():
    for link in re.findall(r'''(?:https?:)?//[a-z0-9.-]+\.[a-z]{2,}[^\s"'<>)]*''', text, flags=re.I):
        if link != 'http://www.w3.org/2000/svg':          # the name of a kind of drawing, nothing is fetched from there
            elsewhere.append(f'{name}: {link}')
ok('no page, script or style sheet names another computer', not elsewhere, elsewhere)

# ---- the elements that the scripts look for
made_in_page = set(re.findall(r'\sid="([^"]+)"', index))
twice = sorted(i for i in made_in_page if len(re.findall(r'\sid="' + re.escape(i) + '"', index)) > 1)
ok('no id stands twice in index.html', not twice, twice)
all_script = '\n'.join(scripts.values())
# ids that scripts give: id: 'x', .id = 'x', and the id handed to slider(). A + after the text means: the id only begins like this.
given = re.findall(r"\bid: '([^']+)'( \+)?", all_script) + re.findall(r"\.id = '([^']+)'( \+)?", all_script) + re.findall(r"\bslider\([^,]+, '([^']+)'( \+)?", all_script)
whole = made_in_page | {text for text, more in given if not more}
begins = {text for text, more in given if more}
unknown = []
for name, text in scripts.items():
    for wanted, more in re.findall(r"\$\('([^']*)'( \+)?", text):
        if more:
            found = wanted in begins or any(i.startswith(wanted) for i in whole)
        else:
            found = wanted in whole or any(wanted.startswith(b) for b in begins)
        if not found:
            unknown.append(f'{name}: {wanted}')
ok('every element that a script looks for is in index.html or made by a script', not unknown, unknown)

tabs = scripts['tabs.js']
tab_names = re.findall(r"^  ([a-z]+): \['", tabs[tabs.index('export const TABS'):tabs.index('export const SETTINGS')], re.M)
setting_names = re.findall(r"^  ([a-z]+): \['", tabs[tabs.index('export const SETTINGS'):tabs.index('export let tab')], re.M)
ok('every tab has its section in index.html', tab_names and all(name in made_in_page for name in tab_names + ['setup']), tab_names)
ok('every page of the settings has its part in index.html', setting_names and all('m_' + name in made_in_page for name in setting_names), setting_names)

# ---- icons, films, the font and the picture
# these seven are drawn since 1.9.0 and never used. They stay, so that the page is the same as before.
SPARE = {'clock', 'drop', 'fast', 'ok', 'puff', 'tag', 'valve'}
drawn = set(re.findall(r'<symbol id="([^"]+)"', index))
without_comments = re.sub(r'<!--.*?-->', '', index, flags=re.S)
used = set(re.findall(r'href="#([^"${]+)"', without_comments + all_script)) | set(re.findall(r"\bicon\('([^']+)'", all_script))
used |= set(re.findall(r"icon\([^)]*\? '([^']+)' : '[^']+'\)", all_script)) | set(re.findall(r"icon\([^)]*\? '[^']+' : '([^']+)'\)", all_script))
used |= set(re.findall(r"^  [a-z]+: \['[^']+', '([^']+)'\],", tabs, re.M))
ok('every icon that is used is drawn in index.html', used and used <= drawn, sorted(used - drawn))
ok('every icon that is drawn is used, but for the seven spare ones', drawn - used == SPARE, sorted(drawn - used))

early = re.findall(r'<link rel="preload" as="image" href="(/[^"]+)">', index)
ok('index.html fetches the photo of the Sort tab with the page, so it is there when the tab opens',
   early == ['/wall_bright.jpg', '/wall_dark.jpg'] and all(f'url({name})' in sheet for name in early), early)

# ---- History shows only numbers that the sorter gives
given = Timing(None)
given.picture(0.012, True)
given.decision(0.008, False)
history = scripts['history.js']
shown = set(re.findall(r'\bt\.([a-z_]+)', history[history.index('function timing'):history.index('export async function')]))
ok('History shows only numbers that the sorter gives for the timing of a batch', shown and shown <= set(given.report(0)),
   sorted(shown - set(given.report(0))))

# ---- the data that is collected for working on the machine
def program(*path):
    with open(os.path.join(os.path.dirname(PAGE), *path), encoding='utf-8') as f:
        return f.read()


collected = program('control', 'collected.py')
about = set(re.findall(r'(\w+)=', re.search(r'def about\(.*?return dict\((.*?)\n\n', collected, re.S).group(1)))
shown = set(re.findall(r'\bd\.([a-z_]+)', history[history.index('function collected'):history.index('export async function')]))
ok('History shows only what the machine says about the data of a batch', shown == {'mb', 'beans', 'checked'} and shown <= about, (shown, about))
settings = scripts['settings.js']
kept = set(re.findall(r'\bkept\.([a-z_]+)', settings[settings.index('export async function loadCollected'):]))
ok('Settings shows only what the machine says about all the data that is kept',
   kept - {'error'} == set(re.findall(r'(\w+)=', re.search(r'def show\(.*?return dict\((.*?)\n', collected, re.S).group(1))), kept)
ok('the keyboard of the touchscreen begins with the numbers in the fields for a count',
   'field.dataset.n = 1' in history and "layer = field.dataset.n ? 'n' : 'a'" in scripts['keyboard.js'])

# ---- every address that the page asks for is one that the machine answers, at the touchscreen and for a phone
door, server = program('raus', 'door.py'), program('control', 'server.py')
names = lambda text, name: set(re.findall(r"'(/?[a-z/.]+)'", re.search(name + r' = \((.*?)\)\n', text, re.S).group(1)))
buttons = set(re.findall(r"\bpost\('(/[a-z]+)'", all_script)) - {'/link'}
fetched = set(re.findall(r"\bfetch\('(/[a-z]+)'", all_script)) - {'/link', '/start'}
ok('the touchscreen may press every button of the page', buttons and buttons - {'/start'} <= {'/' + wish for wish in names(server, 'WISHES')},
   sorted(buttons))
ok('and so may an approved phone', buttons <= names(door, 'BUTTONS'), sorted(buttons - names(door, 'BUTTONS')))
ok('the touchscreen gets everything that the page reads', fetched and all(f"path == '{path}'" in server for path in fetched), sorted(fetched))
ok('and so does an approved phone', fetched <= names(door, 'PAGES'), sorted(fetched - names(door, 'PAGES')))

setup = scripts['setup.js']
films = set(re.findall(r"(?:return|\?|:) '([a-z]+)'", setup[setup.index('function filmFor'):]))
film_folder = os.path.join(PAGE, 'films')
there = {name[:-4] for name in os.listdir(film_folder)} if os.path.isdir(film_folder) else set()
ok('every film of the guided setup is in pi/page/films', films and films <= there, sorted(films - there))
ok('every film in pi/page/films is used', there <= films, sorted(there - films))

pictures = set(re.findall(r'url\((/[^)]+)\)', sheet + pages['connect.html']))
ok('the font and the picture of the style sheets are in pi/page', pictures and all(os.path.isfile(os.path.join(PAGE, p[1:])) for p in pictures), pictures)
ok('wifi.html asks for nothing by a fixed address: the machine serves it under a key', not re.findall(r'''(?:src|href)=|url\(|fetch\('/''', pages['wifi.html']))

# ---- the rules for the text of the files
dash = [name for name, text in {**pages, **scripts, 'style.css': sheet}.items() if '\u2014' in text or '\u2013' in text]
ok('no long dash in the files', not dash, dash)
tabbed = [name for name, text in {**pages, **scripts, 'style.css': sheet}.items() if '\t' in text or '\r' in text]
ok('no tab and no Windows line end in the files', not tabbed, tabbed)

ok.end()
