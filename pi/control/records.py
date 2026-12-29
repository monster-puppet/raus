"""What the machine keeps of its batches: a table for the owner, one line per batch for the apps, and the photos."""
import csv
import json
import os
import time

GRAM = 0.13                            # what one roasted bean weighs, about


class Records:
    def __init__(self, folder, table):
        self.folder = folder
        self.table = table                                         # batches.csv: opens in any spreadsheet
        self.lines = os.path.join(folder, 'results.jsonl')         # one line per batch: the connection program passes them on
        self._read = (None, [])                                    # the lines as they were read last, and what the file looked like then

    # ---- writing
    def note(self, name, started, ended, stats, finished):
        """A row in the table. Batches without a single bean are left out."""
        beans = stats['good'] + stats['rejected']
        if not beans:
            return
        new = not os.path.exists(self.table)
        with open(self.table, 'a', newline='', encoding='utf-8') as f:
            table = csv.writer(f)
            if new:
                table.writerow(['start', 'name', 'beans', 'grams', 'quakers', 'seconds', 'finished'])
            if name[:1] in ('=', '+', '-', '@'):                   # a spreadsheet would take this for a formula
                name = "'" + name
            table.writerow([time.strftime('%Y-%m-%d %H:%M', time.localtime(started)), name, beans, round(beans * GRAM),
                            stats['rejected'], round(ended - started), 'yes' if finished else 'stopped'])

    def keep(self, result):
        """One line for this batch, with the next number, safely on the disk."""
        os.makedirs(self.folder, exist_ok=True)
        before = self.all()
        result['n'] = (before[-1].get('n', 0) if before else 0) + 1
        with open(self.lines, 'ab') as f:
            f.write(b'\n' + json.dumps(result).encode() + b'\n')   # the empty line: a line cut short by a power cut ends there
            f.flush()
            os.fsync(f.fileno())

    # ---- reading
    def all(self, after=0):
        """The batches with a number above `after`, oldest first."""
        try:
            status = os.stat(self.lines)
            stamp = (status.st_size, status.st_mtime_ns)
            if self._read[0] != stamp:                             # only read again when the file has changed
                self._read = (stamp, self._parse())
        except OSError:
            return []
        return [result for result in self._read[1] if result.get('n', 0) > after]

    def _parse(self):
        results = []
        with open(self.lines, encoding='utf-8', errors='replace') as f:
            for line in f:
                try:
                    result = json.loads(line)
                except ValueError:
                    continue                                       # an empty line, or one cut short by a power cut
                if isinstance(result, dict):
                    results.append(result)
        return results

    def history(self, profiles):
        """The last hundred batches for the page, newest first."""
        shown = []
        for result in reversed(self.all()):
            if result['outcome'] == 'cancelled' or not result['beans']:
                continue
            profile = profiles.get(result.get('profile'))
            shown.append(dict(start=time.strftime('%Y-%m-%d %H:%M', time.localtime(result['started'])), name=result['name'],
                              beans=result['beans'], quakers=result['removed'], seconds=result['seconds'],
                              finished='yes' if result['outcome'] == 'finished' else result['outcome'],
                              profile=profile and profile['name'], batch=result.get('batch')))
            if isinstance(result.get('timing'), dict):         # batches from before version 2.1.0 have none
                shown[-1]['timing'] = result['timing']
            if len(shown) == 100:
                break
        return shown

    # ---- photos of what was blown out
    def photo_folder(self, batch):
        return os.path.join(self.folder, 'pictures', batch or '-')

    def photos(self, batch):
        """Up to 24 photos of what this batch blew out, spread over the whole batch: their names."""
        listed = []
        try:
            with open(os.path.join(self.photo_folder(batch), 'list.jsonl'), encoding='utf-8') as f:
                for line in f:
                    try:
                        listed.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        one_per_bean = list({photo['bean']: photo['id'] for photo in listed}.values())
        count = len(one_per_bean)
        return [one_per_bean[i * count // 24] for i in range(24)] if count > 24 else one_per_bean

    def photo(self, batch, name):
        """One of these photos as JPEG, or None."""
        path = os.path.join(self.photo_folder(batch), name + '.jpg')
        if not name.isalnum() or not os.path.exists(path):
            return None
        with open(path, 'rb') as f:
            return f.read()
