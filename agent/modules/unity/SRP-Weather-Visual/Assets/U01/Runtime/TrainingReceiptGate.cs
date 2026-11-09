using System;
using System.Collections.Generic;

namespace SRP.U01
{
    public sealed class TrainingReceiptGate
    {
        private readonly string clientInstanceId;
        private readonly Dictionary<string, DisplayState> states = new();

        public TrainingReceiptGate(string clientInstanceId)
        {
            if (string.IsNullOrEmpty(clientInstanceId)) throw new ArgumentException("Client identity required", nameof(clientInstanceId));
            this.clientInstanceId = clientInstanceId;
        }

        public void Register(ControlEventDto message, ApplyResult result, SessionMirror mirror, int appliedFrame)
        {
            if (!result.Accepted || (mirror.SchemaVersion != "2.4" && mirror.SchemaVersion != "2.5") || message.event_type != "training" ||
                mirror.TrainingEventId != message.event_id || states.ContainsKey(message.event_id)) return;
            states.Add(message.event_id, new DisplayState(message, appliedFrame));
        }

        public bool TryConfirm(string eventId, SessionMirror mirror, int unityFrame, long renderedNs, out TrainingReceiptDto receipt)
        {
            receipt = null;
            if (!states.TryGetValue(eventId, out var state)) return false;
            if (state.Receipt != null) { receipt = state.Receipt; return true; }
            if (unityFrame <= state.AppliedFrame || renderedNs < 0 || !mirror.ConfirmTrainingRendered(eventId)) return false;
            var message = state.Message;
            state.Receipt = new TrainingReceiptDto
            {
                schema_version = mirror.SchemaVersion,
                receipt_id = "TR-" + clientInstanceId + "-" + message.event_id,
                session_id = message.session_id, event_id = message.event_id,
                material_version = message.payload.material_version, block_index = message.payload.block_index,
                kind = message.payload.action == "complete" ? "completed" : "presented",
                unity_frame = unityFrame, rendered_monotonic_ns = renderedNs
            };
            receipt = state.Receipt;
            return true;
        }

        public bool TryGetConfirmed(string eventId, out TrainingReceiptDto receipt)
        {
            receipt = states.TryGetValue(eventId, out var state) ? state.Receipt : null;
            return receipt != null;
        }

        public IEnumerable<TrainingReceiptDto> ConfirmedReceipts()
        {
            foreach (var state in states.Values) if (state.Receipt != null) yield return state.Receipt;
        }

        private sealed class DisplayState
        {
            public DisplayState(ControlEventDto message, int frame) { Message = message; AppliedFrame = frame; }
            public ControlEventDto Message { get; }
            public int AppliedFrame { get; }
            public TrainingReceiptDto Receipt { get; set; }
        }
    }
}
