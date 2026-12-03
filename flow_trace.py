#!/usr/bin/env python3
"""Trace which entry points (HTTP endpoints, jobs) reach a Kotlin function.

Prototype for a code-review helper: given a changed function, list every flow
that reaches it, e.g.

    GET /api/bookings/{id}  BookingController.detail
      -> DefaultBookingManager.detail
      -> DefaultBookingRepository.byId

It is a text-based indexer (no compiler), tuned for constructor-injected
Micronaut/Spring services: `private val repo: SomeRepository` + `repo.method(...)`.

Usage:
  flow_trace.py <repo_root> --target BookingRepository.byId
  flow_trace.py <repo_root> --diff origin/master      # functions changed on this branch
"""
import argparse
import os
import re
import subprocess
import sys
from collections import defaultdict

HTTP_ANNOTATION = re.compile(r'@(Get|Post|Put|Patch|Delete)\s*(?:\(\s*(?:value\s*=\s*|uri\s*=\s*)?"([^"]*)")?')
CONTROLLER_ANNOTATION = re.compile(r'@Controller\s*(?:\(\s*(?:value\s*=\s*)?"([^"]*)")?')
TYPE_DECL = re.compile(r'\b(?:class|interface|object)\s+([A-Z]\w*)')
FUN_DECL = re.compile(r'\bfun\s+(?:<[^>]*>\s*)?(?:[\w.<>?]+\.)?(\w+)\s*\(')
TYPED_NAME = re.compile(r'\b(\w+)\s*:\s*([A-Z]\w*)')
RECEIVER_CALL = re.compile(r'\b(\w+)\s*\??\.\s*(\w+)\s*(?:<[^>()]*>)?\s*[({]')
BARE_CALL = re.compile(r'(?<![.\w])(\w+)\s*\(')
KOTLIN_WORDS = {'if', 'when', 'for', 'while', 'catch', 'return', 'listOf', 'mapOf', 'setOf',
                'require', 'check', 'let', 'also', 'apply', 'run', 'map', 'filter', 'println'}


def strip_comments(text):
    """Blank out comments but keep offsets, so positions still map to lines."""
    def blank(m):
        return re.sub(r'[^\n]', ' ', m.group(0))
    text = re.sub(r'/\*.*?\*/', blank, text, flags=re.S)
    return re.sub(r'//[^\n]*', blank, text)


def matching(text, start, open_ch, close_ch):
    """Index just after the bracket that closes the one at `start`."""
    depth = 0
    for i in range(start, len(text)):
        if text[i] == open_ch:
            depth += 1
        elif text[i] == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


class TypeInfo:
    def __init__(self, name, path, start, end, supertypes):
        self.name, self.path, self.start, self.end = name, path, start, end
        self.supertypes = supertypes
        self.fields = {}          # property name -> type name
        self.route = None         # "/api/bookings" when it is a controller


class Function:
    def __init__(self, owner, name, path, start, end, line_start, line_end, params):
        self.owner, self.name, self.path = owner, name, path
        self.start, self.end = start, end
        self.line_start, self.line_end = line_start, line_end
        self.params = params      # param name -> type name
        self.http = None          # ("GET", "/api/bookings/x") when it is an endpoint

    @property
    def key(self):
        return f'{self.owner}.{self.name}'


class Index:
    def __init__(self, root):
        self.root = root
        self.types = {}
        self.subtypes = defaultdict(set)
        self.functions = []
        self.by_owner_name = defaultdict(list)
        for path in self._kotlin_files():
            self._index_file(path)
        for t in self.types.values():
            for s in t.supertypes:
                self.subtypes[s].add(t.name)

    def _kotlin_files(self):
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d not in ('build', 'test', '.git', '.gradle', 'testFixtures')]
            if '/src/main/' not in dirpath + '/':
                continue
            for f in filenames:
                if f.endswith('.kt'):
                    yield os.path.join(dirpath, f)

    def _index_file(self, path):
        text = strip_comments(open(path, encoding='utf-8', errors='replace').read())
        line_of = _line_lookup(text)
        rel = os.path.relpath(path, self.root)

        file_types = []
        for m in TYPE_DECL.finditer(text):
            header_end = _header_end(text, m.end())
            header = text[m.end():header_end]
            body_start = text.find('{', header_end - 1)
            end = matching(text, body_start, '{', '}') if 0 <= body_start == header_end - 1 else header_end
            t = TypeInfo(m.group(1), rel, m.start(), end, _supertypes(header))
            # Constructor and property declarations: `val name: Type`.
            ctor_open = header.find('(')
            if ctor_open >= 0:
                ctor = header[ctor_open:matching(header, ctor_open, '(', ')')]
                t.fields.update({n: ty for n, ty in TYPED_NAME.findall(ctor)})
            ann = list(CONTROLLER_ANNOTATION.finditer(text, max(0, m.start() - 400), m.start()))
            if ann:
                t.route = ann[-1].group(1) or ''
            self.types.setdefault(t.name, t)
            file_types.append(t)

        for m in re.finditer(r'\b(?:val|var)\s+(\w+)\s*:\s*([A-Z]\w*)', text):
            owner = _innermost(file_types, m.start())
            if owner:
                owner.fields.setdefault(m.group(1), m.group(2))

        http_marks = [(m.start(), m.group(1).upper(), m.group(2) or '') for m in HTTP_ANNOTATION.finditer(text)]
        for m in FUN_DECL.finditer(text):
            owner = _innermost(file_types, m.start())
            if not owner:
                continue                  # top-level functions are out of scope for the prototype
            params_open = m.end() - 1
            params_close = matching(text, params_open, '(', ')')
            params = {n: ty for n, ty in TYPED_NAME.findall(text[params_open:params_close])}
            end = _function_end(text, params_close, owner.end)
            fn = Function(owner.name, m.group(1), rel, m.start(), end,
                          line_of(m.start()), line_of(end - 1), params)
            prev_fun_end = max([f.end for f in self.functions if f.path == rel and f.end <= m.start()], default=owner.start)
            marks = [h for h in http_marks if prev_fun_end <= h[0] < m.start()]
            if marks and owner.route is not None:
                _, verb, sub = marks[-1]
                fn.http = (verb, (owner.route.rstrip('/') + '/' + sub.lstrip('/')).rstrip('/') or '/')
            fn.body = text[params_close:end]
            self.functions.append(fn)
            self.by_owner_name[(owner.name, fn.name)].append(fn)

    def related_types(self, name):
        """The type plus every class that implements/extends it (transitively) and its supertypes."""
        seen, todo = set(), [name]
        while todo:
            n = todo.pop()
            if n in seen:
                continue
            seen.add(n)
            todo.extend(self.subtypes.get(n, ()))
        up, todo = set(), [name]
        while todo:
            n = todo.pop()
            if n in up or n not in self.types:
                continue
            up.add(n)
            todo.extend(self.types[n].supertypes)
        return seen | up

    def resolve(self, type_name, method):
        """Concrete functions a call `x.method()` may land on, when x is declared as type_name."""
        found = []
        for t in self.related_types(type_name):
            found.extend(self.by_owner_name.get((t, method), []))
        # Prefer implementations over interface declarations (no body to read).
        concrete = [f for f in found if re.search(r'[{=]', f.body)]
        return concrete or found


def build_call_graph(index):
    """Both directions of the call graph.

    callers: callee key -> set of caller Functions (walked upward to find entry points).
    callees: Function -> {called Function: offset of its first call in the body} (walked downward
             for the whole picture; the offset keeps children in the order the code calls them).
    """
    callers = defaultdict(set)
    callees = defaultdict(dict)

    def add(fn, target, offset):
        if target is fn:
            return
        callers[target.key].add(fn)
        callees[fn][target] = min(offset, callees[fn].get(target, offset))

    for fn in index.functions:
        owner = index.types[fn.owner]
        scope = dict(owner.fields)
        for sup in index.related_types(fn.owner):
            if sup in index.types:
                for k, v in index.types[sup].fields.items():
                    scope.setdefault(k, v)
        scope.update(fn.params)
        for m in RECEIVER_CALL.finditer(fn.body):
            receiver, method = m.groups()
            type_name = fn.owner if receiver == 'this' else scope.get(receiver)
            if not type_name:
                continue
            for target in index.resolve(type_name, method):
                add(fn, target, m.start())
        for m in BARE_CALL.finditer(fn.body):
            if m.group(1) in KOTLIN_WORDS:
                continue
            for target in index.resolve(fn.owner, m.group(1)):
                add(fn, target, m.start())
    return callers, callees


def flows_to(target, callers):
    """Shortest caller chain from each entry point down to `target`.

    Walks callers breadth-first, so every reachable entry point is found once,
    via its shortest chain. An entry point is an HTTP endpoint, or a function
    nobody calls (scheduled jobs, consumers, factories, dead code).
    """
    next_hop = {target: None}           # function -> the function it calls on the way to target
    queue, entries = [target], []
    while queue:
        fn = queue.pop(0)
        ups = callers.get(fn.key, ())
        if fn.http or not ups:
            entries.append(fn)
            if fn.http:
                continue                 # stop at the endpoint; its own callers are not flows
        for c in sorted(ups, key=lambda f: f.key):
            if c not in next_hop:
                next_hop[c] = fn
                queue.append(c)
    paths = []
    for entry in entries:
        path, fn = [], entry
        while fn is not None:
            path.append(fn)
            fn = next_hop[fn]
        paths.append(path)
    return sorted(paths, key=lambda p: (not p[0].http, p[0].http or (), p[0].key))


def entry_label(fn):
    return f'{fn.http[0]} {fn.http[1]}' if fn.http else f'{fn.key} (no direct caller)'


def parse_patch(patch_text):
    """Changed line ranges per file (new-side line numbers) from a unified diff."""
    changed, path = defaultdict(list), None
    for line in patch_text.splitlines():
        if line.startswith('+++ '):
            path = line[6:] if line.startswith('+++ b/') else None
        m = re.match(r'@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@', line)
        if m and path:
            start = int(m.group(1))
            count = int(m.group(2) if m.group(2) is not None else 1)
            # A pure deletion (count 0) still touches the function around that line.
            changed[path].append((start, start + max(count, 1) - 1))
    return changed


def changed_functions(index, changed):
    """Functions with a body whose line range overlaps a changed range.

    Body-less interface declarations are skipped: when a signature changes, the
    implementation changes too, and that is where the flows are traced from.
    """
    hits = []
    for fn in index.functions:
        if not re.search(r'[{=]', fn.body):
            continue
        if any(a <= fn.line_end and b >= fn.line_start for a, b in changed.get(fn.path, ())):
            hits.append(fn)
    return hits


def layer_of(path):
    if '/controller/' in path:
        return 3, 'controller'
    if 'repository' in path.lower():
        return 1, 'repository'
    return 2, 'manager/service'


class Impact:
    """Everything a report needs: the flows of each changed function and which entry points they reach."""

    def __init__(self, callers, callees, targets):
        self.callees = callees
        self.flows = {fn: flows_to(fn, callers) for fn in targets}
        self.endpoints = defaultdict(set)      # endpoint label -> changed function keys it reaches
        self.other_entries = defaultdict(set)
        entries = {}
        for fn, paths in self.flows.items():
            for p in paths:
                bucket = self.endpoints if p[0].http else self.other_entries
                bucket[entry_label(p[0])].add(fn.key)
                entries[p[0]] = None
        self.entries = sorted(entries, key=lambda f: (not f.http, f.http and f.http[1], f.key))
        # Every function that leads down to a change: the changed ones and all their callers, transitively.
        self.changed = set(self.flows)
        self.leads_to_change, todo = set(self.changed), list(self.changed)
        while todo:
            for caller in callers.get(todo.pop().key, ()):
                if caller not in self.leads_to_change:
                    self.leads_to_change.add(caller)
                    todo.append(caller)

    WHOLE_PICTURE_MAX_LINES = 60

    def whole_picture(self, entry):
        """Call tree from `entry` downward, as text lines, shared by every output format.

        ★ changed, ▶ leads to a change (expanded), · other call (not expanded; `+N calls` below it).
        Children are in the order the code calls them. A function expanded once is not expanded again.
        """
        lines, expanded = [], set()

        def children(fn):
            # Overloads share a key; show each key once, at its first call, preferring one that leads to a change.
            by_key = {}
            for kid, offset in sorted(self.callees.get(fn, {}).items(), key=lambda kv: kv[1]):
                kept = by_key.get(kid.key)
                if kept is None or (kid in self.leads_to_change and kept[0] not in self.leads_to_change):
                    by_key[kid.key] = (kid, kept[1] if kept else offset)
            return sorted(by_key.values(), key=lambda kv: kv[1])

        def walk(fn, prefix, connector):
            if fn in self.changed:
                mark, note = '★', '  (changed)'
            elif fn in self.leads_to_change:
                mark, note = '▶', ''
            else:
                count = len(self.callees.get(fn, ()))
                mark, note = '·', f'  (+{count} calls)' if count else ''
            expand = fn in self.leads_to_change and fn not in expanded
            if fn in self.leads_to_change and fn in expanded:
                note += '  (expanded above)'
            lines.append(f'{prefix}{connector}{mark} {fn.key}{note}')
            if not expand:
                return
            expanded.add(fn)
            kids = children(fn)
            # The root has no connector, so its children start in its own column.
            child_prefix = '' if connector == '' else prefix + ('   ' if connector == '└─ ' else '│  ')
            for i, (kid, _) in enumerate(kids):
                walk(kid, child_prefix, '└─ ' if i == len(kids) - 1 else '├─ ')

        walk(entry, '', '')
        if len(lines) > self.WHOLE_PICTURE_MAX_LINES:
            hidden = len(lines) - self.WHOLE_PICTURE_MAX_LINES
            lines = lines[:self.WHOLE_PICTURE_MAX_LINES] + [f'… {hidden} more line(s) not shown']
        return lines

    def review_path(self):
        """The order to review in, shared by every output format.

        Changed functions come first, by layer (repository -> manager -> controller). Each one carries
        its flows as steps from the changed function's caller up to the entry point. A step is marked
        `is_new=False` when an earlier flow already listed it; a flow with no new step gets `steps=None`.

        Returns [(changed_fn, endpoint_count, other_count, [(entry_label, steps)])],
        where steps is [(Function, is_new)] or None.
        """
        seen, result = set(), []
        for fn in sorted(self.flows, key=lambda f: (layer_of(f.path)[0], f.path, f.line_start)):
            paths = self.flows[fn]
            endpoint_count = sum(1 for p in paths if p[0].http)
            seen.add(fn)
            flows = []
            for p in paths:
                callers = list(reversed(p[:-1]))
                if not callers:
                    continue
                if all(step in seen for step in callers):
                    flows.append((entry_label(p[0]), None))
                    continue
                steps = [(step, step not in seen) for step in callers]
                seen.update(callers)
                flows.append((entry_label(p[0]), steps))
            result.append((fn, endpoint_count, len(paths) - endpoint_count, flows))
        return result


def location(fn):
    """`path:12` or `path:12-20`."""
    end = f'-{fn.line_end}' if fn.line_end != fn.line_start else ''
    return f'{fn.path}:{fn.line_start}{end}'


def render_text(impact):
    print(f'\n{len(impact.endpoints)} HTTP endpoint(s) and {len(impact.other_entries)} other entry point(s) '
          f'reach {len(impact.flows)} changed function(s).')
    print('Review path: changed functions first, then each flow from the change up to its entry point.')
    for number, (fn, endpoint_count, other_count, flows) in enumerate(impact.review_path(), 1):
        print(f'\n{number}. {fn.key} (changed): {endpoint_count} endpoint(s), {other_count} other entry point(s)')
        # Steps are indented two more than the review line; pad so every location starts in one column.
        width = max([len('review the change')] + [len(step.key) for _, steps in flows for step, _ in steps or ()])
        print(f'   [ ] {"review the change":<{width + 2}}  {location(fn)}')
        for label, steps in flows:
            if steps is None:
                print(f'\n   {label}: same path as above')
                continue
            print(f'\n   {label}')
            for step, is_new in steps:
                mark, where = ('[ ]', location(step)) if is_new else (' ↳ ', '(already above)')
                print(f'     {mark} {step.key:<{width}}  {where}')

    print(f'\nWhole picture: call tree of each entry point. {WHOLE_PICTURE_LEGEND}')
    for entry in impact.entries:
        print(f'\n   {entry_label(entry)}')
        for line in impact.whole_picture(entry):
            print(f'     {line}')


WHOLE_PICTURE_LEGEND = '★ changed, ▶ leads to a change, · other call (not expanded)'
COMMENT_MARKER = '<!-- flow-trace -->'
COMMENT_LIMIT = 60000          # GitHub rejects comments over 65,536 characters


def render_markdown(impact, file_url=None):
    def link(path, line=None, line_end=None):
        name = os.path.basename(path)
        lines = f'L{line}' + (f'-L{line_end}' if line_end and line_end != line else '') if line else ''
        label = f'{name}:{lines[1:].replace("-L", "-")}' if lines else name
        if not file_url:
            return f'`{label}`'
        return f'[`{label}`]({file_url}/{path}' + (f'#{lines}' if lines else '') + ')'

    out = [COMMENT_MARKER, '## Flow impact', '']
    if not impact.flows:
        out.append('No Kotlin function bodies changed in this PR.')
        return '\n'.join(out)
    out.append(f'This PR changes **{len(impact.flows)}** function(s). '
               f'They are reached from **{len(impact.endpoints)}** HTTP endpoint(s) '
               f'and **{len(impact.other_entries)}** other entry point(s).')
    out.append('')

    if impact.endpoints:
        out += ['### Endpoints that reach the change', '', '| Endpoint | Changed function(s) it reaches |', '|---|---|']
        for label in sorted(impact.endpoints, key=lambda l: (l.split(' ', 1)[1], l)):
            funcs = ', '.join(f'`{k}`' for k in sorted(impact.endpoints[label]))
            out.append(f'| `{label}` | {funcs} |')
        out.append('')
    if impact.other_entries:
        out += ['### Other entry points', '',
                'Jobs, event handlers and listeners, or functions called in a way this tool cannot follow.', '']
        for label in sorted(impact.other_entries):
            out.append(f'- `{label}`')
        out.append('')

    out += ['### Review path', '',
            'Changed functions first (repository → manager → controller). Under each one, every flow is a '
            'checklist from the changed code up to its entry point. A step already listed above is not repeated.', '']
    for number, (fn, endpoint_count, other_count, flows) in enumerate(impact.review_path(), 1):
        out.append(f'<details open><summary><b>{number}. <code>{fn.key}</code></b> (changed): '
                   f'{endpoint_count} endpoint(s), {other_count} other entry point(s)</summary>')
        out += ['', f'- [ ] Review the change in {link(fn.path, fn.line_start, fn.line_end)}', '']
        for label, steps in flows:
            if steps is None:
                out += [f'**`{label}`**: same path as above, nothing new to review.', '']
                continue
            out += [f'**`{label}`**', '']
            for step, is_new in steps:
                target = f'`{step.key}` in {link(step.path, step.line_start, step.line_end)}'
                out.append(f'- [ ] {target}' if is_new else f'- ↳ {target} (already above)')
            out.append('')
        out += ['</details>', '']

    out += [f'<details><summary><b>Whole picture</b>: call tree of each entry point ({len(impact.entries)})</summary>',
            '', 'Everything each entry point calls, in code order, so you can judge whether the change belongs '
            f'in this layer. {WHOLE_PICTURE_LEGEND}.', '']
    for entry in impact.entries:
        out += [f'**`{entry_label(entry)}`**', '', '```text'] + impact.whole_picture(entry) + ['```', '']
    out += ['</details>', '']

    out.append('<sub>flow-trace: static text analysis of Kotlin sources. It can miss calls made through '
               'interceptors/annotations, handler lists, lambdas and local variables.</sub>')
    body = '\n'.join(out)
    if len(body) > COMMENT_LIMIT:
        body = body[:COMMENT_LIMIT] + '\n\n_Truncated: too many flows to fit in one comment._'
    return body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--target', action='append', default=[], help='Type.method, e.g. BookingRepository.byId')
    ap.add_argument('--diff', help='base ref; trace every function changed since it (git diff base...HEAD)')
    ap.add_argument('--patch', help="unified diff file to trace instead ('-' for stdin), e.g. from `gh pr diff`")
    ap.add_argument('--format', choices=['text', 'markdown'], default='text')
    ap.add_argument('--file-url', help='prefix for file links in markdown, e.g. https://github.com/o/r/blob/<sha>')
    args = ap.parse_args()

    index = Index(args.root)
    callers, callees = build_call_graph(index)
    if args.format == 'text':
        print(f'Indexed {len(index.types)} types, {len(index.functions)} functions, '
              f'{sum(1 for f in index.functions if f.http)} HTTP endpoints.')

    targets = []
    for spec in args.target:
        type_name, method = spec.rsplit('.', 1)
        found = index.resolve(type_name, method)
        if not found:
            sys.exit(f'No function found for {spec}')
        targets.extend(found)
    patch = None
    if args.diff:
        patch = subprocess.run(['git', '-C', args.root, 'diff', '-U0', f'{args.diff}...HEAD', '--', '*.kt'],
                               capture_output=True, text=True, check=True).stdout
    elif args.patch:
        patch = sys.stdin.read() if args.patch == '-' else open(args.patch, encoding='utf-8').read()
    if patch is not None:
        targets.extend(changed_functions(index, parse_patch(patch)))
    elif not targets:
        sys.exit('Nothing to trace: pass --target, --diff or --patch')

    impact = Impact(callers, callees, targets)
    if args.format == 'markdown':
        print(render_markdown(impact, args.file_url))
    else:
        render_text(impact)


def _line_lookup(text):
    starts = [0] + [i + 1 for i, c in enumerate(text) if c == '\n']
    import bisect
    return lambda pos: bisect.bisect_right(starts, pos)


def _header_end(text, pos):
    """End of a type header: just past its opening `{`, or at end of line for body-less types."""
    depth = 0
    for i in range(pos, len(text)):
        c = text[i]
        if c in '(<':
            depth += 1
        elif c in ')>':
            depth -= 1
        elif depth == 0 and c == '{':
            return i + 1
        elif depth == 0 and c == '\n' and text[i + 1:i + 2] not in (' ', '\t', ':', ')') and not text[pos:i].rstrip().endswith((',', ':')):
            return i
    return len(text)


def _supertypes(header):
    # Supertypes follow the last top-level ':' after the constructor parentheses.
    depth, colon = 0, -1
    for i, c in enumerate(header):
        if c in '(<':
            depth += 1
        elif c in ')>':
            depth -= 1
        elif c == ':' and depth == 0:
            colon = i
    if colon < 0:
        return []
    return re.findall(r'\b([A-Z]\w*)\s*(?:<[^{]*?>)?\s*(?:\([^)]*\))?\s*(?:,|\{|$|\bby\b)', header[colon + 1:])


def _innermost(types, pos):
    inside = [t for t in types if t.start <= pos < t.end]
    return min(inside, key=lambda t: t.end - t.start) if inside else None


# The next member after a body-less declaration. Comments are already blanked to
# spaces, so the gap can be any amount of whitespace.
_NEXT_MEMBER = re.compile(r'\s*(?:@|fun\b|val\b|var\b|override\b|private\b|internal\b|protected\b|suspend\b|\})')


def _function_end(text, params_close, owner_end):
    i = params_close
    while i < owner_end and text[i] not in '{=\n':
        i += 1
    # Skip a return type like `: Foo<Bar>` that may sit before the body.
    j = params_close
    depth = 0
    while j < owner_end:
        c = text[j]
        if c in '(<':
            depth += 1
        elif c in ')>':
            depth -= 1
        elif depth == 0 and c == '{':
            return matching(text, j, '{', '}')
        elif depth == 0 and c == '=':
            # Expression body: runs until the next member at the same nesting.
            nxt = re.search(r'\n\s*(?:@|(?:override\s+|private\s+|internal\s+|protected\s+|suspend\s+|open\s+)*(?:fun|val|var)\b)|\n\}', text[j:owner_end])
            return j + nxt.start() if nxt else owner_end
        elif depth == 0 and c == '\n' and _NEXT_MEMBER.match(text, j + 1):
            return j                      # abstract / interface declaration, no body
        j += 1
    return owner_end


if __name__ == '__main__':
    main()
