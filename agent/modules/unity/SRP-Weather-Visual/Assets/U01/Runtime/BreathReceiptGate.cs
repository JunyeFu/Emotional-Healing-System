using System;
using System.Collections.Generic;

namespace SRP.U01
{
    public sealed class BreathReceiptGate
    {
        private readonly string clientId;
        private readonly Dictionary<string, State> states = new();
        public BreathReceiptGate(string clientInstanceId)
        {
            if (string.IsNullOrEmpty(clientInstanceId)) throw new ArgumentException("Client identity required");
            clientId = clientInstanceId;
        }
        public void Register(ControlEventDto message, ApplyResult result, SessionMirror mirror, int appliedFrame)
        {
            if (!result.Accepted || mirror.SchemaVersion != "2.5" || message.event_type != "breath_control" ||
                mirror.BoundedControl?.event_id != message.event_id || states.ContainsKey(message.event_id)) return;
            states.Add(message.event_id, new State { Message = message, AppliedFrame = appliedFrame });
        }
        public bool TryConfirm(string eventId, string stepId, SessionMirror mirror, int unityFrame,
                               long renderedNs, out BreathReceiptDto receipt)
        {
            receipt = null;
            if (!states.TryGetValue(eventId, out var state)) return false;
            var plan = state.Message.payload;
            if (plan.action != "START_NEW_CYCLE" && stepId != null) return false;
            var key = stepId ?? "withdrawn";
            if (state.Receipts.TryGetValue(key, out receipt)) return true;
            if (unityFrame <= state.AppliedFrame || renderedNs < 0 || mirror.BoundedControl?.event_id != eventId) return false;
            if (plan.action == "START_NEW_CYCLE")
            {
                if (mirror.Status != MirrorStatus.Running || Array.Find(plan.steps, s => s.step_id == stepId) == null) return false;
            }
            receipt = new BreathReceiptDto { receipt_id = "BR-" + clientId + "-" + eventId + "-" + key,
                session_id = state.Message.session_id, event_id = eventId,
                cycle_instance_id = plan.action == "START_NEW_CYCLE" ? plan.cycle_instance_id : null,
                step_id = stepId, kind = stepId == null ? "withdrawn" : "step_presented",
                client_instance_id = clientId, clock_domain_id = "unity:" + clientId,
                unity_frame = unityFrame, rendered_monotonic_ns = renderedNs };
            state.Receipts.Add(key, receipt);
            return true;
        }
        public IEnumerable<BreathReceiptDto> ConfirmedReceipts()
        {
            foreach (var state in states.Values) foreach (var receipt in state.Receipts.Values) yield return receipt;
        }
        private sealed class State
        {
            public ControlEventDto Message;
            public int AppliedFrame;
            public readonly Dictionary<string, BreathReceiptDto> Receipts = new();
        }
    }
}
