"""A JSON reader that accepts the shapes AoE2 DE data files actually have.

The game accepts JSON that a strict parser rejects, and shipped data and mods
use that freedom. Observed in real files:

* trailing commas in objects and arrays (`hotkeys.json`,
  `futuravailableunits.json`);
* a top-level object closed early and then continued (`unitcategories.json`);
* members with no separator at all.

Reading these strictly means either refusing to work or, worse, silently
dropping everything after the first defect. This parser accepts them and
counts what it had to tolerate, so the report can say a file was repaired
rather than pretending it was well formed.
"""

from __future__ import annotations

import json
import re
from collections import Counter

NUMBER = re.compile(r'-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?')
WHITESPACE = ' \t\r\n\f\v'


class TolerantJSONError(ValueError):
    pass


class _Parser:
    def __init__(self, text: str):
        self.text = text
        self.index = 0
        self.repairs: Counter = Counter()

    # -- helpers --------------------------------------------------------

    def _skip_whitespace(self) -> None:
        text = self.text
        length = len(text)
        while self.index < length and text[self.index] in WHITESPACE:
            self.index += 1

    def _peek(self) -> str:
        return self.text[self.index] if self.index < len(self.text) else ''

    def _expect(self, character: str) -> None:
        if self._peek() != character:
            raise TolerantJSONError(
                f'expected {character!r} at offset {self.index}, '
                f'found {self._peek()!r}')
        self.index += 1

    # -- grammar --------------------------------------------------------

    def parse(self) -> object:
        self._skip_whitespace()
        value = self._value()
        return value

    def _value(self) -> object:
        character = self._peek()
        if character == '{':
            return self._object()
        if character == '[':
            return self._array()
        if character == '"':
            return self._string()
        return self._literal()

    def _object(self) -> dict:
        self._expect('{')
        members: dict = {}
        while True:
            self._skip_whitespace()
            character = self._peek()
            if character == '':
                self.repairs['unterminated object'] += 1
                break
            if character == '}':
                closing = self.index
                self.index += 1
                probe = self.index
                while probe < len(self.text) and self.text[probe] in WHITESPACE:
                    probe += 1
                # A `}` followed by another key means the object was closed
                # early and the file kept going.
                if probe < len(self.text) and self.text[probe] == '"':
                    self.repairs['premature closing brace'] += 1
                    self.index = probe
                    continue
                del closing
                break
            if character == ',':
                self.index += 1
                probe = self.index
                while probe < len(self.text) and self.text[probe] in WHITESPACE:
                    probe += 1
                if probe < len(self.text) and self.text[probe] == '}':
                    self.repairs['trailing comma in object'] += 1
                else:
                    self.repairs['separator without member'] += 1
                continue
            if character != '"':
                raise TolerantJSONError(
                    f'expected a member name at offset {self.index}, '
                    f'found {character!r}')
            key = self._string()
            self._skip_whitespace()
            if self._peek() == ':':
                self.index += 1
            else:
                self.repairs['missing colon'] += 1
            self._skip_whitespace()
            members[key] = self._value()
            self._skip_whitespace()
            # A member that is neither followed by a separator nor by the end
            # is simply read as the next member.
            if self._peek() not in (',', '}', ''):
                self.repairs['missing comma'] += 1
        return members

    def _array(self) -> list:
        self._expect('[')
        items: list = []
        while True:
            self._skip_whitespace()
            character = self._peek()
            if character == '':
                self.repairs['unterminated array'] += 1
                break
            if character == ']':
                self.index += 1
                break
            if character == ',':
                self.index += 1
                probe = self.index
                while probe < len(self.text) and self.text[probe] in WHITESPACE:
                    probe += 1
                if probe < len(self.text) and self.text[probe] == ']':
                    self.repairs['trailing comma in array'] += 1
                else:
                    self.repairs['empty list element'] += 1
                continue
            items.append(self._value())
            self._skip_whitespace()
            if self._peek() == ',':
                self.index += 1
                probe = self.index
                while probe < len(self.text) and self.text[probe] in WHITESPACE:
                    probe += 1
                if probe < len(self.text) and self.text[probe] == ']':
                    self.repairs['trailing comma in array'] += 1
            elif self._peek() not in (']', ''):
                self.repairs['missing comma'] += 1
        return items

    def _string(self) -> str:
        self._expect('"')
        text = self.text
        length = len(text)
        characters: list[str] = []
        while self.index < length:
            character = text[self.index]
            self.index += 1
            if character == '"':
                return ''.join(characters)
            if character == '\\':
                if self.index >= length:
                    break
                escape = text[self.index]
                self.index += 1
                if escape == 'u':
                    digits = text[self.index:self.index + 4]
                    try:
                        characters.append(chr(int(digits, 16)))
                    except ValueError:
                        self.repairs['bad unicode escape'] += 1
                        characters.append(escape)
                    self.index += 4
                    continue
                characters.append({'n': '\n', 't': '\t', 'r': '\r',
                                   'b': '\b', 'f': '\f'}.get(escape, escape))
                continue
            if character in '\n\r\t':
                # Raw control characters are invalid in JSON strings but the
                # game tolerates them.
                self.repairs['raw control character in string'] += 1
            characters.append(character)
        raise TolerantJSONError(f'unterminated string from offset {self.index}')

    def _literal(self) -> object:
        text = self.text
        for word, value in (('true', True), ('false', False), ('null', None)):
            if text.startswith(word, self.index):
                self.index += len(word)
                return value
        match = NUMBER.match(text, self.index)
        if not match:
            raise TolerantJSONError(
                f'cannot read a value at offset {self.index}: '
                f'{text[self.index:self.index + 24]!r}')
        self.index = match.end()
        raw = match.group()
        return float(raw) if any(c in raw for c in '.eE') else int(raw)


def loads(text: str) -> tuple[object, dict[str, int]]:
    """Parse `text`, returning the value and a summary of what was tolerated."""
    try:
        return json.loads(text), {}
    except json.JSONDecodeError:
        pass
    parser = _Parser(text)
    value = parser.parse()
    return value, dict(sorted(parser.repairs.items()))


def describe_repairs(repairs: dict[str, int]) -> str:
    if not repairs:
        return ''
    parts = ', '.join(f'{count} x {name}' for name, count in repairs.items())
    return f'tolerated non-standard JSON: {parts}'


def repair(text: str) -> tuple[str, list[str]]:
    """Make a file the game reads but a JSON parser does not strictly valid.

    The two files this exists for (the Rome at War datamod's
    `futuravailableunits.json` and `hotkeys.json`) carry four kinds of damage:

    * a container that was never closed (`"Units": [ …` then the next building
      object, or a hotkey entry left open before its array's `]`);
    * a trailing comma before a closer (`"RequiredAge": 4,`);
    * a comma that belongs to the enclosing array where the object it follows
      was never closed (an entry ends, `,` separates the entries);
    * two values with no comma between them at all.

    The walk keeps both the container stack and what the current position
    expects, and repairs exactly those four shapes. Anything else is left alone,
    and the result is only returned when it parses strictly - so a file this
    cannot fix stays the way it was rather than becoming a plausible-looking
    document with content invented or dropped.
    """
    fixed, notes = _rewrite(text)
    try:
        json.loads(fixed)
    except json.JSONDecodeError:
        return text, []
    return fixed, notes


def _rewrite(text: str) -> tuple[str, list[str]]:
    """The walk behind `repair`: returns the rewritten text and its notes."""
    out: list[str] = []
    stack: list[str] = []
    notes: list[str] = []
    expect = 'value'                     # value | key | after-value

    def insert(token: str, where: int, what: str) -> None:
        out.append(token)
        notes.append(f'inserted {what} before offset {where}')

    index = 0
    while index < len(text):
        char = text[index]
        if char in ' \t\r\n':
            out.append(char)
            index += 1
            continue
        if char == '"':
            end = index + 1
            escape = False
            while end < len(text):
                if escape:
                    escape = False
                elif text[end] == '\\':
                    escape = True
                elif text[end] == '"':
                    end += 1
                    break
                end += 1
            token = text[index:end]
            if stack and stack[-1] == '{' and expect == 'key':
                out.append(token)
                expect = 'colon'
            else:
                if expect == 'after-value':
                    insert(',', index, 'a missing comma')
                out.append(token)
                expect = 'after-value'
            index = end
            continue
        if char in '{[':
            if stack and stack[-1] == '{' and expect != 'value':
                # The object ended here; this token starts something in the
                # container that holds it.
                insert('}', index, 'the missing brace of the previous object')
                stack.pop()
                expect = 'value'
                continue
            if expect == 'after-value':
                insert(',', index, 'a missing comma')
            out.append(char)
            stack.append(char)
            expect = 'key' if char == '{' else 'value'
            index += 1
            continue
        if char in '}]':
            wanted = '{' if char == '}' else '['
            if stack and stack[-1] != wanted:
                closer = '}' if stack[-1] == '{' else ']'
                insert(closer, index, 'the missing closer of ' +
                       ('an object' if closer == '}' else 'a list'))
                stack.pop()
                expect = 'after-value'
                continue
            if stack:
                stack.pop()
            out.append(char)
            expect = 'after-value'
            index += 1
            continue
        if char == ',':
            probe = index + 1
            while probe < len(text) and text[probe] in ' \t\r\n':
                probe += 1
            following = text[probe] if probe < len(text) else ''
            if following in '}]' or not following:
                notes.append(f'removed a trailing comma at offset {index}')
                index += 1
                continue
            if stack and stack[-1] == '{' and following in '{[':
                # The comma separates the enclosing array's elements: the object
                # it follows was never closed.
                insert('}', index, 'the missing brace of the previous object')
                stack.pop()
                out.append(char)
                expect = 'value'
                index += 1
                continue
            out.append(char)
            expect = 'key' if stack and stack[-1] == '{' else 'value'
            index += 1
            continue
        if char == ':':
            out.append(char)
            expect = 'value'
            index += 1
            continue
        end = index
        while end < len(text) and text[end] not in ' \t\r\n,}]:':
            end += 1
        if stack and stack[-1] == '{' and expect == 'key':
            # A bare value where a member name belongs: the object ended here.
            insert('}', index, 'the missing brace of the previous object')
            stack.pop()
            expect = 'value'
            continue
        if expect == 'after-value':
            insert(',', index, 'a missing comma')
            expect = 'value'
            continue
        out.append(text[index:end])
        expect = 'after-value'
        index = end

    while stack:
        closer = '}' if stack.pop() == '{' else ']'
        out.append(closer)
        notes.append(f'appended {closer!r} at the end of the file')
    return ''.join(out), notes
