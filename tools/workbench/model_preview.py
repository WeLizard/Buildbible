"""Explicit owner smoke tool for configured model backends; never applies a master.

Without --execute it prints a plan and makes no HTTP requests. --probe is a
read-only metadata request, not a verified generation. Outputs use a new folder.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from buildbible.extensions.texture_workbench.model_backends import (
    ModelBackendError, TextureInputError, probe_model_backend, render_model_preview,
)


def read_limited(path, maximum):
    with Path(path).open('rb') as handle:
        data = handle.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError('Input exceeds the supported size')
    return data


def write_json(path, value):
    # Only our newly allocated output folder, not the common project job journal.
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', encoding='utf-8') as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2, allow_nan=False)
        handle.flush(); os.fsync(handle.fileno())
    os.replace(tmp, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binding', type=Path, required=True, help='Explicitly reviewed owner JSON, never auto-discovered')
    parser.add_argument('--source', type=Path)
    parser.add_argument('--mask', type=Path)
    parser.add_argument('--prompt')
    parser.add_argument('--out', type=Path)
    parser.add_argument('--probe', action='store_true')
    parser.add_argument('--execute', action='store_true', help='Authorize this model request (may incur costs)')
    parser.add_argument('--allow-remote', action='store_true', help='Authorize upload to the configured HTTPS provider')
    parser.add_argument('--resume-ticket', type=Path, help='Trusted saved Comfy ticket for the SAME inputs/prompt/binding')
    args = parser.parse_args()
    try:
        binding = json.loads(read_limited(args.binding, 2 * 1024 * 1024))
        if args.probe:
            result = probe_model_backend(binding, allow_remote=args.allow_remote)
            print(json.dumps(result, ensure_ascii=True))
            return 0 if result['ready'] else 1
        if not args.source or not args.mask or not args.prompt:
            parser.error('Model preview requires --source, --mask and --prompt')
        if not args.execute:
            print(json.dumps({'status': 'plan_only', 'backend_id': binding.get('id'),
                              'next': 'Review binding, then pass --execute; remote uploads also need --allow-remote.'}))
            return 0
        if not args.out:
            parser.error('--execute requires a NEW --out folder')
        source = read_limited(args.source, 64 * 1024 * 1024)
        mask = read_limited(args.mask, 64 * 1024 * 1024)
        ticket = json.loads(read_limited(args.resume_ticket, 16384)) if args.resume_ticket else None
        args.out.mkdir(parents=True, exist_ok=False)
        def prepared(value):
            write_json(args.out / 'prepared.json', value)
        def submitted(value):
            write_json(args.out / 'ticket.json', value)
        try:
            result = render_model_preview(source, mask, config=binding, prompt=args.prompt,
                expected_source_sha256=hashlib.sha256(source).hexdigest(),
                allow_model_request=True, allow_remote=args.allow_remote, resume_ticket=ticket,
                on_prepared=prepared, on_submitted=submitted)
        except ModelBackendError as exc:
            write_json(args.out / 'error.json', {'code': exc.code, 'ticket': exc.ticket,
                       'remote_may_be_running': exc.remote_may_be_running, 'retry_automatically': False})
            raise
        (args.out / 'preview.png').write_bytes(result.png)
        write_json(args.out / 'receipt.json', result.receipt)
        print(json.dumps({'status': 'preview', 'owner_approved': False, 'output': str(args.out)}, ensure_ascii=True))
        return 0
    except (ValueError, OSError, ModelBackendError) as exc:
        print(json.dumps({'error': str(exc), 'applied': False}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
