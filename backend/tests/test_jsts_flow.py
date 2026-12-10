"""JS parser: Flow-typed files, junk names and callback naming."""
import os
import tempfile

from app.parsers.jsts_parser import JSTSParser, _deflow

FLOW_SOURCE = """/**
 * @flow
 */
import type {Fiber} from './ReactInternalTypes';
export opaque type Reason = 0 | 1;
type Dispatch<A> = A => void;
let current: ?Fiber = null;

export function scheduleUpdate(fiber: Fiber, lane: ?number): void {
  if (fiber !== null) {
    for (let i = 0; i < 2; i++) {
      helper(fiber);
    }
  }
}

function helper(fiber: Fiber): {|done: boolean|} {
  pending.forEach(transition => {
    track(transition);
  });
  return {done: true};
}

export const batched = <A, R>(fn: A => R, a: A): R => fn(a);
"""


def _parse(source: str):
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(source)
        path = f.name
    try:
        return JSTSParser(language='javascript').parse_file(path)
    finally:
        os.unlink(path)


def test_deflow_keeps_line_numbers():
    assert _deflow(FLOW_SOURCE).count('\n') == FLOW_SOURCE.count('\n')


def test_flow_file_yields_real_functions_only():
    result = _parse(FLOW_SOURCE)
    names = {f['name'] for f in result['functions']}
    assert {'scheduleUpdate', 'helper', 'batched'} <= names
    assert not names & {'if', 'for', 'return', 'while'}


def test_arrow_callback_is_not_named_after_its_parameter():
    result = _parse(FLOW_SOURCE)
    names = {f['name'] for f in result['functions']}
    assert 'transition' not in names
    # The call inside the callback is still recorded, on the line where it is made
    track = [c for c in result['calls'] if c['name'] == 'track']
    assert track and track[0]['line'] == 19


def test_line_numbers_match_source():
    result = _parse(FLOW_SOURCE)
    lines = {f['name']: f['line'] for f in result['functions']}
    assert lines['scheduleUpdate'] == 9
    assert lines['helper'] == 17
