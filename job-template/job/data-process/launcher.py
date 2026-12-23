"""特征处理算子 launcher：单 launcher + --process_type 分发

契约：--input 一个或多个表格文件；--output 输出 CSV 路径（多输出算子填目录）；
算子实现见 processors/，参数语义见 README.md。
"""
import argparse
import os
import sys
import traceback

from processors import REGISTRY
from table_io import parse_input_list, read_table, write_table


def str2bool(value):
    if isinstance(value, bool):
        return value
    if str(value).lower() in ('true', '1', 'yes', 'y'):
        return True
    if str(value).lower() in ('false', '0', 'no', 'n'):
        return False
    raise argparse.ArgumentTypeError('布尔参数只接受 true/false，当前: %s' % value)


def add_process_args(parser):
    """23 个算子的类型专属参数（默认 None，由各算子按需校验并取缺省值）"""
    parser.add_argument('--subset', type=str, default=None)
    parser.add_argument('--keep', type=str, default=None)
    parser.add_argument('--threshold', type=float, default=None)
    parser.add_argument('--columns', type=str, default=None)
    parser.add_argument('--strategy', type=str, default=None)
    parser.add_argument('--fill_value', type=str, default=None)
    # 布尔参数兼容平台两种下发形态：只给参数名（=true）或 true/false 值
    parser.add_argument('--drop_first', type=str2bool, nargs='?', const=True, default=False)
    parser.add_argument('--max_categories', type=int, default=None)
    parser.add_argument('--method', type=str, default=None)
    parser.add_argument('--action', type=str, default=None)
    parser.add_argument('--n_components', type=int, default=None)
    parser.add_argument('--whiten', type=str2bool, nargs='?', const=True, default=False)
    parser.add_argument('--expressions', type=str, default=None)
    parser.add_argument('--label', type=str, default=None)
    parser.add_argument('--metrics', type=str, default=None)
    parser.add_argument('--on', type=str, default=None)
    parser.add_argument('--how', type=str, default=None)
    parser.add_argument('--mode', type=str, default=None)
    parser.add_argument('--sql', type=str, default=None)
    parser.add_argument('--by', type=str, default=None)
    parser.add_argument('--ascending', type=str2bool, nargs='?', const=True, default=True)
    parser.add_argument('--na_position', type=str, default=None)
    parser.add_argument('--operation', type=str, default=None)
    parser.add_argument('--name', type=str, default=None)
    parser.add_argument('--n_features', type=int, default=None)
    parser.add_argument('--stat', type=str, default=None)
    parser.add_argument('--dtype', type=str, default=None)
    parser.add_argument('--func', type=str, default=None)
    parser.add_argument('--window', type=int, default=None)
    parser.add_argument('--degree', type=int, default=None)
    # dct 变换专属：type 1-4 / 正逆 / norm（正逆一致才可往返）
    parser.add_argument('--dct_type', type=int, default=None)
    parser.add_argument('--inverse', type=str2bool, nargs='?', const=True, default=False)
    parser.add_argument('--norm', type=str, default=None)
    parser.add_argument('--delimiter', type=str, default=None)
    parser.add_argument('--test_size', type=float, default=None)
    parser.add_argument('--n', type=int, default=None)
    parser.add_argument('--frac', type=float, default=None)
    parser.add_argument('--random_state', type=int, default=None)
    parser.add_argument('--n_bins', type=int, default=None)


def build_parser():
    parser = argparse.ArgumentParser('数据表格处理算子（特征处理）')
    parser.add_argument('--process_type', required=True, help='算子类型，取值见 README')
    parser.add_argument('--input', nargs='+', required=True, help='输入表格文件，可多次给出或逗号分隔')
    parser.add_argument('--output', required=True, help='输出 CSV 路径；多输出算子填目录')
    add_process_args(parser)
    return parser


def run(args):
    """读入全部输入表并分发给对应处理器，返回 {输出文件名: DataFrame}"""
    if args.process_type not in REGISTRY:
        raise ValueError('未知 process_type: %s（已注册: %s）' % (
            args.process_type, ','.join(sorted(REGISTRY))))
    dfs = [read_table(path) for path in parse_input_list(args.input)]
    return REGISTRY[args.process_type](args, dfs)


def write_outputs(outputs, output):
    """单结果且 --output 以 .csv 结尾时写该文件；否则视为目录按 key 逐个写出"""
    if len(outputs) == 1 and output.lower().endswith('.csv'):
        write_table(next(iter(outputs.values())), output)
        return
    os.makedirs(output, exist_ok=True)
    for name, df in outputs.items():
        write_table(df, os.path.join(output, name))


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        outputs = run(args)
        write_outputs(outputs, args.output)
    except Exception as e:
        # 失败必须可见：完整栈 + 非零退出码，不吞异常
        traceback.print_exc()
        print('算子执行失败: %s' % e, file=sys.stderr)
        return 1
    print('算子 %s 执行完成，输出: %s' % (args.process_type, args.output))
    return 0


if __name__ == '__main__':
    sys.exit(main())
