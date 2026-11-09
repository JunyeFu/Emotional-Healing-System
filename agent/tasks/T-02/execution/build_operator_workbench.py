"""Native TD builder; reuse A-theme primitives in a dedicated project only."""
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SHELL = '/project1/T01_TelemetryPanel/WorkbenchA'


def build(candidate):
    if not Path(project.folder).resolve().is_relative_to(REPO / 'agent/local'):
        raise RuntimeError('T02_BUILD_REQUIRES_PRIVATE_PROJECT')
    source = REPO / 'agent/tasks/T-01/execution/build_workbench_a.py'
    namespace = dict(globals(), __file__=str(source), __name__='t02_a_theme_primitives')
    exec(compile(source.read_text(encoding='utf-8'), str(source), 'exec'), namespace)
    shell = namespace['_build'](save_candidate=False)
    panel, text, setp, bounds = (namespace[name] for name in ('panel', 'text', 'setp', 'bounds'))
    logic = shell.op('Logic')
    primitives = logic.create(textDAT, 't02_primitives')
    primitives.text = '__file__ = ' + repr(str(source)) + '\n__name__ = "t02_primitives"\n' + source.read_text(encoding='utf-8')
    header = shell.op('Content/Header')
    bounds(header.op('state'), width='=parent().width - 344')
    state = header.op('state')
    setp(state, type='multiline', wordwrap=True, fontsize='=14 if parent().width < 928 else 18')
    tools = header.op('Tools')
    bounds(tools, x='=parent().width - 336', top=4, width=336, height=40)

    def callback(node, name, action):
        dat = logic.create(panelexecuteDAT, name)
        setp(dat, panels=node.path, panelvalue='lselect', offtoon=True)
        dat.text = 'def onOffToOn(panelValue):\n    op(' + repr(SHELL + '/Logic/operator_runtime') + ').module.action(' + repr(action) + ')\n'
        node.store('t02_callback', dat.path)

    for name, label, x, width, action in (
        ('bookmark', '人工标记', 96, 112, 'manual_mark'),
        ('circle_x', '中止请求', 216, 120, 'ask_abort')):
        wrapper = tools.op(name)
        bounds(wrapper, x=x, width=width, height=40)
        wrapper.par.top = ''
        buttons = wrapper.findChildren(type=buttonCOMP)
        if len(buttons) != 1:
            raise RuntimeError('T02_NATIVE_BUTTON_AMBIGUOUS: ' + repr([child.path for child in buttons]))
        button = buttons[0]
        button.par.enable = False
        wrapper.store('operator_button_path', button.path)
        button.par.top = ''
        label_node = text(wrapper, 'operator_label', label, align='center', size=17)
        label_node.par.enable = False
        callback(button, 'operator_' + name, action)
        logic.op('help_' + name).text = label + '：仅核验过能力的2.4开发会话'

    audit = shell.op('Content/Pages/audit')
    audit.op('pending').destroy()
    filters = panel(audit, 'filters', top=32, height=38, background='neutral')
    for i, (name, label) in enumerate((('all', '全部'), ('alarm', '告警'), ('request', '请求'))):
        cell = panel(filters, name, x=i * 88, width=88, height=38, background='neutral')
        label_node = text(cell, 'label', label, align='center')
        callback(label_node, 'filter_' + name, 'filter:' + name)
    reconnect = panel(filters, 'reconnect', x='=parent().width - 148', width=148, height=38)
    callback(text(reconnect, 'label', '重新核验能力', align='center'), 'reconnect', 'reconnect')
    text(audit, 'notice', '本机确认告警只改显示，不改变质量或会话。', top=70, height=30, ink='muted')
    confirmation = panel(audit, 'confirmation', top=102, height=72, background='neutral', border=True)
    text(confirmation, 'question', '确认向Python请求中止本会话？', width='=parent().width - 300', size=18)
    for name, label, x, action in (('confirm', '确认中止', '=parent().width - 288', 'confirm_abort'),
                                   ('cancel', '取消', '=parent().width - 144', 'cancel_abort')):
        cell = panel(confirmation, name, x=x, top=16, width=132, height=40)
        callback(text(cell, 'label', label, align='center', size=18), 'abort_' + name, action)
    confirmation.par.display = False
    body = panel(audit, 'operator_rows', top=102, height='=parent().height - 104')
    setp(body, pvscrollbar='auto', scrollbarthickness=12, mousewheel=True)
    text(body, 'empty', '未配对：请求控件已禁用。', height=64, ink='muted', wrap=True)
    content = shell.op('Content')
    context = content.op('Context')
    context.op('session').par.w.expr = 'parent().width if parent().width < 928 else parent().width * .50'
    for name in ('mode', 'schema', 'weather', 'position', 'segment', 'cue', 'row_line'):
        context.op(name).par.display.expr = 'parent().width >= 928'
    metadata = text(context, 'compact_metadata', '', top=68, height=46, size=14, wrap=True)
    metadata.par.display.expr = 'parent().width < 928'
    footer = content.op('Footer')
    bounds(footer, top='=parent().height - me.height', height='=48 if parent().width < 928 else 32')
    bounds(footer.op('age'), width='=parent().width if parent().width < 928 else parent().width * .60',
           height='=24 if parent().width < 928 else 32')
    bounds(footer.op('link'), x='=0 if parent().width < 928 else parent().width * .60',
           top='=24 if parent().width < 928 else 0',
           width='=parent().width if parent().width < 928 else parent().width * .40',
           height='=24 if parent().width < 928 else 32')
    footer.op('link').par.alignx.expr = "'left' if parent().width < 928 else 'right'"
    for node in (footer.op('age'), footer.op('link')):
        node.par.fontsize.expr = '14 if parent().width < 928 else 16'
    pages = content.op('Pages')
    pages.par.h.expr = 'parent().height - (280 if parent().width < 928 else 264)'
    overview = pages.op('overview')
    setp(overview, pvscrollbar='auto', scrollbarthickness=12, mousewheel=True)
    main = overview.op('main')
    main.par.h.expr = '416 if parent().width < 928 else min(240, parent().height - 208)'
    for name, top, height in (('signals', 0, 184), ('follow', 192, 224)):
        node = main.op(name)
        original = {p: (getattr(node.par, p).expr if getattr(node.par, p).mode != ParMode.CONSTANT
                        else repr(getattr(node.par, p).eval())) for p in ('x', 'y', 'w', 'h')}
        for key, compact in dict(x='0', y=f'parent().height - {top} - me.height',
                                 w='parent().width - 14', h=str(height)).items():
            getattr(node.par, key).expr = f'({compact}) if parent().width < 928 else ({original[key]})'
    feedback = overview.op('feedback')
    feedback.par.h.expr = '220 if parent().width < 928 else 112'
    feedback.op('row_line').par.display.expr = 'parent().width >= 928'
    for i, name in enumerate(('confidence', 'recovery', 'locked', 'fallback', 'reason', 'error')):
        node = feedback.op(name)
        original = {p: (getattr(node.par, p).expr if getattr(node.par, p).mode != ParMode.CONSTANT
                        else repr(getattr(node.par, p).eval())) for p in ('x', 'y', 'w', 'h')}
        for key, compact in dict(x='0', y=f'parent().height - {28+i*32} - me.height',
                                 w='parent().width - 14', h='32').items():
            getattr(node.par, key).expr = f'({compact}) if parent().width < 928 else ({original[key]})'
    counters = overview.op('counters')
    counters.par.h.expr = '136 if parent().width < 928 else 80'
    from workbench_view import COUNTERS
    for i, key in enumerate(COUNTERS):
        node = counters.op(key[0])
        bounds(node, x=f'=parent().width * ({i%3}/3 if parent().width < 928 else {i}/6)',
               top=f'={24+(i//3)*56} if parent().width < 928 else 24',
               width='=parent().width / (3 if parent().width < 928 else 6)', height=56)
    # Use the installed Chinese face directly in this Windows native candidate.
    for node in shell.findChildren(type=textCOMP):
        node.par.fontfile = 'C:/Windows/Fonts/msyh.ttc'
    execute = logic.create(executeDAT, 'operator_runtime')
    runtime = Path(__file__).with_name('operator_workbench_runtime.py')
    execute.text = runtime.read_text(encoding='utf-8')
    setp(execute, active=True, framestart=True)
    # Save the unpaired default graph before any in-memory capability is consumed.
    shell.op('Content/Footer/link').par.text = '请求：未配对 · 开发候选'
    if not project.save(str(candidate)):
        raise RuntimeError('T02_CANDIDATE_SAVE_FAILED')
    return shell


if __name__ == '__main__':
    raise RuntimeError('Invoke build with an explicit private candidate path')
