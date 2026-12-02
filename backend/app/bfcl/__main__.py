"""CourseFlow BFCL-style evaluation.

  python -m app.bfcl generate --out ../eval/bfcl          # write data/ and possible_answer/
  python -m app.bfcl run --out ../eval/bfcl --tier prompt # model, BFCL prompting mode (Ollama)
  python -m app.bfcl run --out ../eval/bfcl --tier agent  # agent end-to-end (+ structured AST); *_test DB only
  python -m app.bfcl report --out ../eval/bfcl            # score/ tables, CSV and SVG charts
"""
import argparse

from . import dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('generate', 'run', 'report'):
        command = commands.add_parser(name)
        command.add_argument('--out', default='../eval/bfcl', help='Evaluation directory (default ../eval/bfcl).')
        if name == 'run':
            command.add_argument('--tier', choices=('prompt', 'agent'), required=True)
            command.add_argument('--limit', type=int, default=None, help='Entries per category (for a quick check).')
            command.add_argument('--group', action='append', choices=('single_turn', 'live', 'multi_turn', 'agentic'),
                                 help='Agent tier: only these groups.')
    args = parser.parse_args(argv)
    if args.command == 'generate':
        counts = dataset.write(args.out)
        print(f'{sum(counts.values())} entries:', ', '.join(f'{key} {value}' for key, value in counts.items()))
    elif args.command == 'run':
        from . import runner
        runner.run(args.out, args.tier, args.limit, args.group)
    else:
        from . import report
        for path in report.write(args.out):
            print(path)


if __name__ == '__main__':
    main()
