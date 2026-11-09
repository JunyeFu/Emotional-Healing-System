"""Oracles: 05-control-spec R01-R10 and section 4; synthetic parameters only."""
from dataclasses import replace

import pytest

from srp_session_core.config import load_breath_protocol_config

NS = 1_000_000_000


def parameters():
    from srp_session_core.bounded_control import DevelopmentControlParameters
    return DevelopmentControlParameters(
        parameter_set_id='SYNTHETIC-NOT-FROZEN',
        slowdown_limit=0.5, single_change_limit=0.1, return_rate=0.05,
        rate_window_cycles=2, stability_window_cycles=2, phase_window_cycles=2,
        rate_tolerance=0.05, phase_offset_min_ns=NS,
        phase_span_limit_ns=NS // 4, phase_alignment_tolerance_ns=NS // 4,
        freshness_limit_ns=60 * NS, buffer_single_limit_ns=4 * NS,
        buffer_total_limit_ns=10 * NS,
        absolute_step_limits_seconds={'inhale_1': 6, 'hold_1': 3, 'exhale_1': 6, 'hold_2': 3},
    )


def context(**changes):
    from srp_session_core.bounded_control import ControlContext
    initial = ControlContext(
        runtime_mode='dev_replay', assignment_arm='native_bounded_adaptive',
        ideal=load_breath_protocol_config().modules['storm'], now_ns=30 * NS,
        current_mode='IDEAL_TRACKING', current_scale=0.0,
        at_cycle_boundary=True, remaining_ns=120 * NS, operator_action='advance',
        resume_transition_remaining_ns=0, buffer_elapsed_ns=0, buffer_total_used_ns=0,
    )
    return replace(initial, **changes)


def observation(*, ratio=1.2, offset_ns=0, usable=True):
    from srp_session_core.bounded_control import ControlObservation, CycleEvidence
    ideal = load_breath_protocol_config().modules['storm']
    guidance = {s.step_id: int(s.duration_seconds * NS) for s in ideal.steps}
    actual = {s.step_id: int(s.duration_seconds * NS * (ratio if s.phase != 'hold' else 1))
              for s in ideal.steps}
    cycles = tuple(CycleEvidence(
        cycle_id=f'X-{i}', completed_ns=(10 + i * 12) * NS,
        available_ns=(11 + i * 12) * NS,
        actual_durations_ns=dict(actual), guidance_durations_ns=dict(guidance),
        correspondence_valid=True, phase_offset_ns=offset_ns,
    ) for i in range(2))
    return ControlObservation(
        observed_ns=29 * NS, quality_usable=usable, recovery_window_ready=True,
        alignment_ready=False, cycles=cycles,
    )


def test_r07_scaling_uses_next_cycle_and_never_extends_hold():
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(), observation(), parameters())
    assert decision.rule == 'R07' and decision.mode == 'SLOWDOWN'
    assert decision.action == 'START_NEW_CYCLE'
    assert decision.scale == pytest.approx(0.1)
    assert [s.duration_seconds for s in decision.steps] == pytest.approx([3.3, 3, 3.3, 3])
    assert decision.used_cycle_ids == ('X-0', 'X-1')
    midcycle = decide_breath_control(context(at_cycle_boundary=False), observation(), parameters())
    assert midcycle.rule == 'R06' and midcycle.action == 'KEEP_CURRENT_CYCLE'
    assert midcycle.scale == 0


@pytest.mark.parametrize('usable', [True, False])
def test_a_keeps_i_and_does_not_read_x_even_if_history_is_invalid(usable):
    from srp_session_core.bounded_control import decide_breath_control
    obs = observation(usable=usable)
    obs = replace(obs, cycles=(obs.cycles[0], obs.cycles[0]))
    decision = decide_breath_control(
        context(assignment_arm='fixed_open_loop', current_scale=0.3), obs, parameters())
    assert decision.action == 'START_NEW_CYCLE'
    assert decision.scale == 0
    assert [s.duration_seconds for s in decision.steps] == [3, 3, 3, 3]
    assert decision.actual_feedback_mode == 'NOT_PRESENTED'
    assert decision.used_cycle_ids == ()


@pytest.mark.parametrize('arm', ['fixed_open_loop', 'native_bounded_adaptive'])
@pytest.mark.parametrize('action', ['stop', 'discomfort'])
def test_r01_withdraws_immediately_before_budget_pause_or_quality(arm, action):
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(
        assignment_arm=arm, operator_action=action, remaining_ns=0,
        current_mode='PAUSED', at_cycle_boundary=False), observation(usable=False), parameters())
    assert (decision.rule, decision.mode, decision.action) == ('R01', 'STOPPED', 'WITHDRAW')
    assert decision.steps == () and decision.used_cycle_ids == ()


@pytest.mark.parametrize('remaining,boundary', [(0, False), (11 * NS, True)])
def test_r02_never_starts_partial_cycle_or_adds_time(remaining, boundary):
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(
        remaining_ns=remaining, at_cycle_boundary=boundary, operator_action='pause'),
        observation(), parameters())
    assert (decision.rule, decision.mode, decision.action) == ('R02', 'ENDING', 'WITHDRAW')
    assert decision.steps == ()


def test_budget_uses_proposed_whole_cycle_and_does_not_interrupt_current_one_early():
    from srp_session_core.bounded_control import decide_breath_control
    # I is 12 seconds, but the proposed next G is 12.6 seconds.
    decision = decide_breath_control(context(remaining_ns=12 * NS), observation(), parameters())
    assert decision.rule == 'R02' and decision.steps == ()
    current = decide_breath_control(context(
        remaining_ns=NS, at_cycle_boundary=False), observation(), parameters())
    assert current.rule == 'R06' and current.action == 'KEEP_CURRENT_CYCLE'


@pytest.mark.parametrize('arm', ['fixed_open_loop', 'native_bounded_adaptive'])
def test_r03_pause_and_common_resume_transition_do_not_hold_last_step(arm):
    from srp_session_core.bounded_control import decide_breath_control
    paused = decide_breath_control(context(
        assignment_arm=arm, operator_action='pause', at_cycle_boundary=False),
        observation(usable=False), parameters())
    assert (paused.rule, paused.mode, paused.action) == ('R03', 'PAUSED', 'WITHDRAW')
    assert paused.steps == ()
    resumed = decide_breath_control(context(
        assignment_arm=arm, current_mode='PAUSED', operator_action='resume',
        resume_transition_remaining_ns=2 * NS), observation(usable=False), parameters())
    assert resumed.rule == 'R03' and resumed.mode == 'RESUME_TRANSITION'
    assert resumed.steps == () and resumed.used_cycle_ids == ()


@pytest.mark.parametrize('obs_change', [
    {'quality_usable': False}, {'observed_ns': 31 * NS}, {'observed_ns': -31 * NS},
])
def test_r04_bad_unknown_or_stale_q_interrupts_even_midcycle(obs_change):
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(at_cycle_boundary=False),
        replace(observation(), **obs_change), parameters())
    assert (decision.rule, decision.mode, decision.action) == ('R04', 'NEUTRAL', 'WITHDRAW')
    assert decision.steps == () and decision.actual_feedback_mode == 'UNAVAILABLE'


@pytest.mark.parametrize('ready,boundary', [(False, True), (True, False)])
def test_r05_does_not_resume_on_first_packet_or_inside_interrupted_cycle(ready, boundary):
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(
        current_mode='NEUTRAL', current_scale=0.2, at_cycle_boundary=boundary),
        replace(observation(), recovery_window_ready=ready), parameters())
    assert decision.rule == 'R05' and decision.mode == 'NEUTRAL' and decision.steps == ()


def test_r05_recovery_starts_new_cycle_without_replaying_old_x_or_resetting_scale():
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(current_mode='NEUTRAL', current_scale=0.2),
        observation(), parameters())
    assert decision.rule == 'R05' and decision.action == 'START_NEW_CYCLE'
    assert decision.scale == 0.2 and decision.used_cycle_ids == ()
    assert [s.duration_seconds for s in decision.steps] == pytest.approx([3.6, 3, 3.6, 3])


def test_r07_rejects_entire_plan_at_absolute_limit_without_clipping():
    from srp_session_core.bounded_control import decide_breath_control
    limits = dict(parameters().absolute_step_limits_seconds, inhale_1=3.1)
    decision = decide_breath_control(context(), observation(), replace(parameters(),
        absolute_step_limits_seconds=limits))
    assert decision.rule == 'R07' and decision.mode == 'NEUTRAL'
    assert decision.steps == () and decision.scale == 0
    assert decision.requested_scale == pytest.approx(0.1)
    assert decision.reason == 'ABSOLUTE_STEP_LIMIT'


def test_r07_does_not_continue_when_still_slow_at_total_scale_limit():
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(current_scale=0.5),
        observation(ratio=1.8), parameters())
    assert decision.rule == 'R07' and decision.mode == 'NEUTRAL'
    assert decision.steps == () and decision.scale == 0.5
    assert decision.reason == 'SLOWDOWN_LIMIT_REACHED'


def test_fade_uses_one_scale_preserves_second_inhale_ratio_and_needs_all_steps():
    from srp_session_core.bounded_control import decide_breath_control
    ideal = load_breath_protocol_config().modules['fade']
    limits = {'inhale_1': 5, 'inhale_2': 3, 'exhale_1': 12}
    cfg = replace(parameters(), absolute_step_limits_seconds=limits)
    original = observation()
    cycles = tuple(replace(c,
        actual_durations_ns={'inhale_1': 3 * NS, 'inhale_2': 1_800_000_000,
                             'exhale_1': 7_200_000_000},
        guidance_durations_ns={'inhale_1': 2_500_000_000, 'inhale_2': 1_500_000_000,
                               'exhale_1': 6 * NS}) for c in original.cycles)
    obs = replace(original, cycles=cycles)
    decision = decide_breath_control(context(ideal=ideal), obs, cfg)
    assert decision.rule == 'R07'
    assert [s.duration_seconds for s in decision.steps] == pytest.approx([2.75, 1.65, 6.6])
    incomplete = tuple(replace(c, actual_durations_ns={
        k: v for k, v in c.actual_durations_ns.items() if k != 'inhale_2'}) for c in cycles)
    rejected = decide_breath_control(context(ideal=ideal), replace(obs, cycles=incomplete), cfg)
    assert rejected.rule == 'R10' and rejected.scale == 0 and rejected.used_cycle_ids == ()


@pytest.mark.parametrize('cycle_change', [
    {'completed_ns': 31 * NS, 'available_ns': 32 * NS},
    {'available_ns': 31 * NS}, {'completed_ns': -31 * NS},
    {'correspondence_valid': False},
])
def test_future_unavailable_stale_or_unmatched_cycle_cannot_support_adjustment(cycle_change):
    from srp_session_core.bounded_control import decide_breath_control
    obs = observation()
    obs = replace(obs, cycles=(obs.cycles[0], replace(obs.cycles[1], **cycle_change)))
    decision = decide_breath_control(context(), obs, parameters())
    assert decision.rule == 'R10' and decision.scale == 0 and decision.used_cycle_ids == ()


def test_r07_uses_x_over_valid_g_to_trigger_and_x_over_i_for_scale_demand():
    from srp_session_core.bounded_control import decide_breath_control
    obs = observation(ratio=1.5)
    # Current G already slowed 20%; X/G=1.25, X/I=1.5 => 0.2 + 0.1 = 0.3.
    cycles = tuple(replace(c, guidance_durations_ns={
        k: round(v * (1.2 if k in {'inhale_1', 'exhale_1'} else 1))
        for k, v in c.guidance_durations_ns.items()}) for c in obs.cycles)
    decision = decide_breath_control(context(current_scale=0.2),
        replace(obs, cycles=cycles), parameters())
    assert decision.rule == 'R07' and decision.scale == pytest.approx(0.3)


def test_development_candidate_cannot_be_used_as_formal_applied_g():
    from srp_session_core.bounded_control import decide_breath_control
    from srp_session_core.errors import SessionCoreError
    with pytest.raises(SessionCoreError, match='BOUNDED_FORMAL_FORBIDDEN'):
        decide_breath_control(context(runtime_mode='formal'), observation(), parameters())
    decision = decide_breath_control(context(), observation(), parameters())
    assert decision.candidate_only is True
    assert decision.evidence_scope == 'DEVELOPMENT_PLAN_NOT_APPLIED_OR_RENDERED'


def following_slow_g(scale, *, offset_ns=0):
    obs = observation(ratio=1 + scale, offset_ns=offset_ns)
    return replace(obs, cycles=tuple(replace(c,
        guidance_durations_ns=dict(c.actual_durations_ns)) for c in obs.cycles))


def test_r08_pure_phase_translation_buffers_without_slowing_or_hold_steps():
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(), observation(ratio=1, offset_ns=2 * NS), parameters())
    assert (decision.rule, decision.mode, decision.action) == ('R08', 'PHASE_BUFFER', 'WAIT_NATURAL')
    assert decision.scale == 0 and decision.steps == ()
    assert decision.buffer_remaining_ns == 4 * NS
    assert decision.actual_feedback_mode == 'NEUTRAL_RELIABLE_RESPONSE'
    assert decision.used_cycle_ids == ('X-0', 'X-1')
    mixed = decide_breath_control(context(), observation(ratio=1.2, offset_ns=2 * NS), parameters())
    assert mixed.rule == 'R07' and mixed.scale == pytest.approx(0.1)


@pytest.mark.parametrize('offsets', [(2 * NS, -2 * NS), (2 * NS, 3 * NS), (None, 2 * NS)])
def test_r08_cannot_realign_inconsistent_or_unknown_phase(offsets):
    from srp_session_core.bounded_control import decide_breath_control
    obs = following_slow_g(0.2)
    obs = replace(obs, cycles=tuple(replace(c, phase_offset_ns=o)
        for c, o in zip(obs.cycles, offsets)))
    decision = decide_breath_control(context(current_scale=0.2, current_mode='SLOWDOWN'),
        obs, parameters())
    assert decision.rule == 'R10' and decision.scale == 0.2


def test_r08_buffer_does_not_reset_deadline_and_reserves_next_whole_cycle():
    from srp_session_core.bounded_control import decide_breath_control
    obs = observation(ratio=1, offset_ns=2 * NS)
    # Entry may use only 1 second of the remaining total-buffer budget.
    entry = decide_breath_control(context(buffer_total_used_ns=9 * NS), obs, parameters())
    assert entry.rule == 'R08' and entry.buffer_remaining_ns == NS
    # 13 seconds left: 1 second buffer plus one 12-second cycle; no added time.
    reserve = decide_breath_control(context(remaining_ns=13 * NS), obs, parameters())
    assert reserve.buffer_remaining_ns == NS
    continuing = decide_breath_control(context(current_mode='PHASE_BUFFER',
        at_cycle_boundary=False, buffer_elapsed_ns=3 * NS, buffer_total_used_ns=3 * NS),
        obs, parameters())
    assert continuing.rule == 'R08' and continuing.buffer_remaining_ns == NS
    assert continuing.steps == ()


@pytest.mark.parametrize('elapsed,total', [(4 * NS, 4 * NS), (NS, 10 * NS)])
def test_r08_exhausted_buffer_never_waits_forever(elapsed, total):
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(current_mode='PHASE_BUFFER',
        at_cycle_boundary=False, buffer_elapsed_ns=elapsed, buffer_total_used_ns=total),
        observation(ratio=1, offset_ns=2 * NS), parameters())
    assert decision.rule == 'R08' and decision.mode == 'NEUTRAL'
    assert decision.steps == () and decision.buffer_remaining_ns == 0


def test_r08_restarts_only_on_reliable_alignment_window_and_boundary():
    from srp_session_core.bounded_control import decide_breath_control
    obs = replace(observation(ratio=1), alignment_ready=True)
    base = context(current_mode='PHASE_BUFFER', current_scale=0.2,
        buffer_elapsed_ns=NS, buffer_total_used_ns=NS)
    restarted = decide_breath_control(base, obs, parameters())
    assert restarted.rule == 'R08' and restarted.action == 'START_NEW_CYCLE'
    assert restarted.scale == 0.2 and restarted.used_cycle_ids == ()
    for ctx, evidence in [(replace(base, at_cycle_boundary=False), obs),
                          (base, replace(obs, recovery_window_ready=False))]:
        waiting = decide_breath_control(ctx, evidence, parameters())
        assert waiting.rule == 'R08' and waiting.action == 'WAIT_NATURAL'
        assert waiting.steps == ()
    failed_q = decide_breath_control(base, replace(obs, quality_usable=False), parameters())
    assert failed_q.rule == 'R04' and failed_q.mode == 'NEUTRAL'


def test_r08_cannot_buffer_when_no_reserve_for_current_bounded_cycle():
    from srp_session_core.bounded_control import decide_breath_control
    obs = following_slow_g(0.2, offset_ns=2 * NS)
    decision = decide_breath_control(context(current_scale=0.2, remaining_ns=13 * NS),
        obs, parameters())
    # Current bounded G takes 13.2 seconds. Do not silently reset to I to fit it.
    assert decision.rule == 'R02' and decision.mode == 'ENDING' and decision.steps == ()


@pytest.mark.parametrize('scale,expected,mode', [(0.2, 0.15, 'RETURN'), (0.02, 0, 'IDEAL_TRACKING')])
def test_r09_stable_g_following_returns_at_next_cycle_without_claiming_i_attainment(scale, expected, mode):
    from srp_session_core.bounded_control import decide_breath_control
    obs = following_slow_g(scale)
    decision = decide_breath_control(context(current_mode='SLOWDOWN', current_scale=scale),
        obs, parameters())
    assert decision.rule == 'R09' and decision.mode == mode
    assert decision.scale == pytest.approx(expected) and decision.action == 'START_NEW_CYCLE'
    assert decision.used_cycle_ids == ('X-0', 'X-1')
    assert not hasattr(decision, 'i_attainment')
    inside = decide_breath_control(context(current_mode='SLOWDOWN', current_scale=scale,
        at_cycle_boundary=False), obs, parameters())
    assert inside.rule == 'R06' and inside.scale == scale


def test_r10_small_jitter_does_not_trigger_slowdown_buffer_or_return():
    from srp_session_core.bounded_control import decide_breath_control
    obs = following_slow_g(0.2, offset_ns=NS // 2)
    decision = decide_breath_control(context(current_mode='SLOWDOWN', current_scale=0.2),
        obs, parameters())
    assert decision.rule == 'R10' and decision.scale == 0.2


@pytest.mark.parametrize('arm', ['fixed_open_loop', 'native_bounded_adaptive'])
def test_common_resume_restarts_whole_cycle_with_a_independent_of_q(arm):
    from srp_session_core.bounded_control import decide_breath_control
    ctx = context(assignment_arm=arm, current_mode='RESUME_TRANSITION',
        resume_transition_remaining_ns=0)
    decision = decide_breath_control(ctx, observation(usable=False), parameters())
    if arm == 'fixed_open_loop':
        assert decision.action == 'START_NEW_CYCLE' and decision.scale == 0
        assert decision.actual_feedback_mode == 'NOT_PRESENTED'
    else:
        assert decision.rule == 'R04' and decision.action == 'WITHDRAW'
    recovered = decide_breath_control(ctx, observation(), parameters())
    assert recovered.action == 'START_NEW_CYCLE' and recovered.used_cycle_ids == ()


@pytest.mark.parametrize('mode,rule', [('STOPPED', 'R01'), ('ENDING', 'R02')])
def test_terminal_modes_cannot_restart_from_later_good_packets(mode, rule):
    from srp_session_core.bounded_control import decide_breath_control
    decision = decide_breath_control(context(current_mode=mode), observation(), parameters())
    assert decision.rule == rule and decision.action == 'WITHDRAW' and decision.steps == ()


@pytest.mark.parametrize('limit', [float('inf'), float('nan')])
def test_freshness_configuration_must_have_finite_bound(limit):
    from srp_session_core.bounded_control import decide_breath_control
    from srp_session_core.errors import SessionCoreError
    with pytest.raises(SessionCoreError, match='BOUNDED_CONFIG_INVALID'):
        decide_breath_control(context(), observation(), replace(parameters(), freshness_limit_ns=limit))
