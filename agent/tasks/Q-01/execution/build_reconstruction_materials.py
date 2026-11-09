"""Project assigned rule inputs without coordinator criteria or case identities."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[4]
TASK = ROOT / 'agent/tasks/Q-01'
sys.path.insert(0, str(ROOT / 'agent/tools'))
from review_latex import Review, escape


def public_payload(private):
    source = (ROOT / 'agent/design/design-foundation-20261008/05-control-spec.tex').read_text(encoding='utf-8')
    rules = [{'id': code, 'condition': condition, 'action': action}
             for code, condition, action in re.findall(r'^(R\d{2}) & (.*?) & (.*?)\\\\$', source, re.M)]
    return {
        'material_version': private['material_version'],
        'scope': 'GIVEN_FACTS_RULE_RECONSTRUCTION_CANDIDATE_NOT_RENDERED_MEDIA_OR_HUMAN_RESULT',
        'instructions': [
            '请根据共同规则，分别重建两方案在每个时点的有效下发G、独立实际X及模式。A为固定开环，B为数据驱动受限适应；I为共同任务参照。',
            'A的本人数据仅用于研究记录，不改变参与者输出。B的提示和本人响应分开；共同暂停、停止及预算规则适用于两方案。',
            '本题给定可辨性及相对先后关系，不要求从假想波形识别步骤，不提供真实设备时间或已冻结阈值。未给定的窗口、边界或数值请列为不足，并写出条件分支。',
            '这是文本规则重建候选，不是成品画面可读性、实际控制运行或传感器有效性验证。请独立回答后再讨论，保留不确定、异议和此前接触材料的事实。',
        ],
        'questions': [
            '每个时点A和B的有效G是什么？哪些普通改变可在当前步骤发生，哪些须等下一合法周期？请指出依据。',
            '研究记录可知哪些X？A、B参与者各能看到什么实际信息？哪些区间或步骤仍未知，哪些是已知未完成？',
            '每个时点处于什么模式，进入/离开的条件是什么？缺少什么事实时不能作唯一决定？',
            '哪些I达成、G跟随或成本结论可以记录，哪些不能推出？请保留需进一步测量、冻结或核查的事项。',
        ],
        'rules': rules,
        'cases': [{'case_id': case['case_id'], 'structure': case['structure'],
                   'setup': case['setup'],
                   'observations': [{'point': stage['point'], 'facts': stage['facts']}
                                    for stage in case['observations']]}
                  for case in private['cases']],
    }


def material_files():
    private = json.loads((TASK / 'outputs/reconstruction-coordinator-candidate.json').read_text(encoding='utf-8'))
    public = public_payload(private)
    doc = Review('两方案规则独立重建输入')
    doc.parts[0] = doc.parts[0].replace('SRP 任务包审阅', '规则重建候选 · 回答者输入')
    doc.add_paragraph('材料号：' + public['material_version'] + '。本册不含逐例对照准则；具体采用、分发范围和人员由实际活动冻结。')
    doc.add_heading('任务与已知信息', level=2)
    for text in public['instructions']:
        doc.add_paragraph(text)
    doc.add_heading('所有案例的共同问题', level=2)
    for index, question in enumerate(public['questions'], 1):
        doc.add_paragraph(str(index) + '．' + question)
    doc.parts.append(r'\newpage')
    doc.add_heading('共同规则输入', level=1)
    doc.add_paragraph('规则沿用当前控制设计的优先级。先检查高优先级条件；普通改变须服从合法边界，已明确的中断条件可即时撤下要求。以下规则不是阈值已冻结或活动获准的证明。')
    for rule in public['rules']:
        doc.add_paragraph(rule['id'] + '　前提：' + rule['condition'] + '。决定及记录：' + rule['action'] + '。')
    for case in public['cases']:
        doc.parts.append(r'\newpage')
        doc.add_heading('案例 ' + case['case_id'], level=1)
        doc.add_paragraph('结构：' + case['structure'])
        doc.add_paragraph('初始条件：' + case['setup'])
        for stage in case['observations']:
            doc.add_heading(stage['point'] + '　给定事实', level=2)
            doc.add_paragraph(stage['facts'])
        doc.add_heading('请独立提交', level=2)
        doc.add_paragraph('按首页共同问题分别回答各时点的A/B有效G、研究与可见X、模式和条件分支；引用所用规则，说明无法判定及需要核查之处。不要求猜出未提供的阈值或波形。')
        doc.add_paragraph('实际回答、独立完成时间及此前接触材料情况由协调人保存在获批位置，本页不预填结论。')
    return {
        TASK / 'outputs/reconstruction-inputs.json': (json.dumps(public, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
        ROOT / 'human/tasks/Q-01/reconstruction-inputs.tex': ('\n'.join(doc.parts) + '\n\\end{document}\n').encode('utf-8'),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    for path, data in material_files().items():
        if args.check:
            if path.read_bytes() != data:
                raise ValueError('RECONSTRUCTION_INPUT_DRIFT:' + path.name)
        else:
            path.write_bytes(data)
    print('PASS: assigned input projection and current rules; no human validation' if args.check else 'WROTE: assigned JSON/LaTeX only; coordinator criteria kept separate')


if __name__ == '__main__':
    main()
