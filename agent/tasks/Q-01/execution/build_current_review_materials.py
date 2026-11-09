"""Extract Chinese-only backtranslation inputs from the current working draft."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
TASK = ROOT / 'agent/tasks/Q-01'
sys.path.insert(0, str(ROOT / 'agent/tools'))
from review_latex import Review, escape


def material_files():
    design = json.loads((ROOT / 'agent/design/design-foundation-20261008/operational-design.json').read_text(encoding='utf-8'))
    draft = design['materials']['primary_measurement']['working_chinese_form']
    # Whitelist deliberately excludes English items, scoring groups and review hints.
    payload = {
        'material_version': 'ZH-REVIEW-01',
        'instruction': draft['instruction'],
        'anchors': draft['anchors'],
        'items': [{'id': item['id'], 'text': item['zh_draft']} for item in draft['items']],
    }
    doc = Review('中文用词独立回译材料')
    doc.parts[0] = doc.parts[0].replace('SRP 任务包审阅', '中文工作稿 · 独立回译')
    doc.add_paragraph('材料号：' + payload['material_version'] + '。内部审阅工作稿，不作正式施测。请独立回译中文题项、指导语和五级选项，可另记歧义；完成前不接收英文原项、评分归属或预期译法。')
    doc.add_heading('指导语', level=2)
    doc.add_paragraph(payload['instruction'])
    doc.add_heading('五级选项', level=2)
    doc.add_paragraph('；'.join(f'{key}：{value}' for key, value in payload['anchors'].items()) + '。')
    doc.add_heading('中文题项', level=2)
    doc.parts.append(r'\begin{tabular}{p{16mm}p{135mm}}')
    for item in payload['items']:
        doc.parts.append(escape(item['id']) + ' & ' + escape(item['text']) + r' \\')
    doc.parts.append(r'\end{tabular}')
    return {
        TASK / 'outputs/backtranslation-input.json': (json.dumps(payload, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
        ROOT / 'human/tasks/Q-01/backtranslation-input.tex': ('\n'.join(doc.parts) + '\n\\end{document}\n').encode('utf-8'),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    for path, data in material_files().items():
        if args.check:
            if path.read_bytes() != data:
                raise ValueError('REVIEW_INPUT_DRIFT:' + path.name)
        else:
            path.write_bytes(data)
    print('PASS: Chinese-only input matches current working draft; real review not executed' if args.check else 'WROTE: Chinese-only JSON and LaTeX; compile and inspect PDF separately')


if __name__ == '__main__':
    main()
