using UnityEngine;

namespace SRP.U01
{
    [RequireComponent(typeof(U01RuntimeBridge))]
    public sealed class ConditionTrainingPanel : MonoBehaviour
    {
        private U01RuntimeBridge bridge;
        private ControlEventDto current;
        private Font font;
        private GUIStyle headingStyle;
        private GUIStyle bodyStyle;
        private GUIStyle noteStyle;

        public bool Visible => current != null;
        public string LastRenderedEventId { get; private set; }

        private void OnEnable()
        {
            bridge = GetComponent<U01RuntimeBridge>();
            bridge.ControlAccepted += AcceptControl;
            font = Font.CreateDynamicFontFromOSFont("Microsoft YaHei", 24);
        }

        private void OnDisable()
        {
            bridge.ControlAccepted -= AcceptControl;
            current = null;
            if (font != null) Destroy(font);
            headingStyle = bodyStyle = noteStyle = null;
        }

        private void AcceptControl(ControlEventDto message)
        {
            if (message.event_type == "training") current = message;
            else if (message.event_type == "start" || message.event_type == "abort" || message.event_type == "end") current = null;
        }

        private void OnGUI()
        {
            if (current == null) return;
            var size = Mathf.Clamp(Screen.width / 48, 18, 28);
            headingStyle ??= new GUIStyle(GUI.skin.label) { font = font, fontSize = size + 10, wordWrap = true };
            bodyStyle ??= new GUIStyle(GUI.skin.label) { font = font, fontSize = size, wordWrap = true };
            noteStyle ??= new GUIStyle(GUI.skin.label) { font = font, fontSize = 16, wordWrap = true };
            headingStyle.fontSize = size + 10;
            bodyStyle.fontSize = size;
            headingStyle.normal.textColor = bodyStyle.normal.textColor = new Color(.9f, .94f, .94f);
            noteStyle.normal.textColor = new Color(.65f, .78f, .78f);
            GUI.depth = -1000;
            var previousColor = GUI.color;
            GUI.color = new Color(.055f, .085f, .1f);
            GUI.DrawTexture(new Rect(0, 0, Screen.width, Screen.height), Texture2D.whiteTexture);
            GUI.color = previousColor;
            var margin = Mathf.Clamp(Screen.width * .08f, 28, 120);
            var width = Screen.width - margin * 2;
            GUI.Label(new Rect(margin, 22, width, 55), "文字预览 · 尚未包含示范片段或配音", noteStyle);
            GUI.Label(new Rect(margin, 82, width, 100), current.payload.heading, headingStyle);
            GUI.Label(new Rect(margin, 180, width, Screen.height - 232), current.payload.body, bodyStyle);
            var progress = current.payload.action == "complete" ? "预览结束" : $"{current.payload.block_index + 1} / 7";
            GUI.Label(new Rect(margin, Screen.height - 42, width, 32), progress, noteStyle);
            if (Event.current.type == EventType.Repaint && LastRenderedEventId != current.event_id &&
                bridge.ConfirmTrainingRendered(current.event_id)) LastRenderedEventId = current.event_id;
        }
    }
}
