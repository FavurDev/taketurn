using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Windows.Forms;

namespace TakeTurn.Window
{
    /// <summary>The bar under the game. It is ours and not the page's: it takes no focus by itself, asks for nothing and covers nothing.
    /// "Details" opens a short text over it, and the player's own way to clear what the site keeps here.</summary>
    internal sealed class Bar : Panel
    {
        private const string Label = "Isolated browser";
        private const string Message = "TakeTurn uses a separate browser profile. If this game asks you to sign in again, that\u2019s normal.";
        private const string Off = "Unmute", On = "Mute";  // what a press does
        private const string Heading = "How sign-in works";
        private const string Explains = "This game uses a TakeTurn browser profile separate from your usual browser. You may need to sign in here. The site can remember you between launches while your session is valid.";

        private static readonly bool Plain = SystemInformation.HighContrast;  // then the colors are the player's
        private static readonly Color Ground = Plain ? SystemColors.Window : Color.FromArgb(0x11, 0x1c, 0x29), Open = Plain ? SystemColors.Window : Color.FromArgb(0x15, 0x23, 0x33);
        private static readonly Color Bright = Plain ? SystemColors.WindowText : Color.FromArgb(0xf7, 0xf9, 0xfb), Soft = Plain ? SystemColors.WindowText : Color.FromArgb(0xe5, 0xec, 0xf4);
        private static readonly Color Mint = Plain ? SystemColors.HotTrack : Color.FromArgb(0x7d, 0xf9, 0xa3), Line = Plain ? SystemColors.WindowText : Color.FromArgb(0x35, 0x44, 0x57);

        private readonly Words label = new Words(Label, Bright, true), message = new Words(Message, Soft, false), heading = new Words(Heading, Bright, true);
        private readonly Words explains = new Words(Explains, Soft, false), warning = new Words("", Soft, false), result = new Words("", Mint, false);
        private readonly Press details = new Press("Details", Mint, Ground) { Arrow = true }, reset = new Press("Clear this site\u2019s data", Bright, Plain ? SystemColors.Window : Color.FromArgb(0x22, 0x33, 0x46), Line);
        private readonly Press sound = new Press(Off, Mint, Ground);
        private readonly Press cancel = new Press("Cancel", Bright, Plain ? SystemColors.Window : Color.FromArgb(0x22, 0x33, 0x46), Line);
        private readonly Press confirm = new Press("Clear data", Plain ? SystemColors.HighlightText : Color.FromArgb(0x17, 0x18, 0x21), Plain ? SystemColors.Highlight : Color.FromArgb(0xff, 0xba, 0x91));
        private readonly Panel info = new Still { BackColor = Open, Visible = false, AutoScroll = true };
        private bool asking, loud;

        public event Action Clear, Changed, Sound;

        public Bar()
        {
            BackColor = Ground;
            AccessibleName = "TakeTurn";
            AccessibleRole = AccessibleRole.Grouping;
            info.AccessibleName = "Browser profile";
            info.AccessibleRole = AccessibleRole.Grouping;
            label.Icon = true;
            info.Controls.AddRange(new Control[] { heading, explains, reset, warning, cancel, confirm, result });
            Controls.AddRange(new Control[] { label, message, sound, details, info });
            int order = 0;
            foreach (Control one in new Control[] { sound, details, info, reset, cancel, confirm }) one.TabIndex = order++;
            sound.Click += (_, __) =>
            {
                Loud = !Loud;
                Sound?.Invoke();
            };
            details.Click += (_, __) => Show(!info.Visible);
            reset.Click += (_, __) => Ask(true);
            cancel.Click += (_, __) => Ask(false);
            confirm.Click += (_, __) =>
            {
                asking = false;
                result.Text = "Clearing...";
                Shape();
                details.Focus();  // the button is gone, and the page gets no focus by itself
                Clear?.Invoke();
            };
        }

        public bool IsOpen => info.Visible;
        public string Origin { get; set; } = "";

        /// <summary>The game may be heard. Each window starts without it.</summary>
        public bool Loud
        {
            get => loud;
            set
            {
                loud = value;
                sound.Text = sound.AccessibleName = loud ? On : Off;
                Shape();
            }
        }

        private void Show(bool open)
        {
            info.Visible = open;
            details.Open = open;
            asking = false;
            result.Text = "";
            Shape();
            details.Focus();
        }

        private void Ask(bool ask)
        {
            asking = ask;
            result.Text = "";
            warning.Text = $"Clear the TakeTurn profile for {Origin}? This signs you out here and removes site data for all games sharing this profile, including local saves. Your usual browser is unaffected.";
            Shape();
            (ask ? cancel : reset).Focus();
        }

        public void Cleared(bool worked)
        {
            result.Text = worked ? "Cleared. The site starts fresh." : "That did not work. Close this window, and try again.";
            Shape();
        }

        protected override bool ProcessDialogKey(Keys key)
        {
            if (key != Keys.Escape || !info.Visible) return base.ProcessDialogKey(key);
            if (asking) Ask(false); else Show(false);
            return true;
        }

        private void Shape()
        {
            Changed?.Invoke();
            PerformLayout();
        }

        private int Px(float size) => (int)Math.Round(size * DeviceDpi / 96f);

        /// <summary>Its height for a window this wide and high. The text takes as many lines as it needs, and nothing is cut off.</summary>
        public int High(int wide, int most)
        {
            int bar = Strip(wide, false);
            if (!info.Visible) return bar;
            int body = Body(wide, false);
            return bar + Math.Min(body, Math.Max(Px(120), most * 3 / 4 - bar));  // in a small window this part scrolls
        }

        protected override void OnLayout(LayoutEventArgs args)
        {
            base.OnLayout(args);
            if (Width == 0) return;
            int bar = Strip(Width, true);
            info.SetBounds(0, bar, Width, Math.Max(0, Height - bar));
            if (info.Visible) Body(info.Height < Body(Width, false) ? Width - SystemInformation.VerticalScrollBarWidth : Width, true);
        }

        /// <summary>The strip that is always there: one line in a wide window, two rows in a narrow one.</summary>
        private int Strip(int wide, bool place)
        {
            float logical = wide * 96f / DeviceDpi;
            int side = Px(logical >= 990 ? 20 : logical >= 500 ? 16 : 10), gap = Px(12), edge = Px(6);
            Size button = details.Needs(), quiet = sound.Needs(), name = label.Needs(int.MaxValue);
            int both = quiet.Width + Px(4) + button.Width, first = wide - side - both;
            if (logical >= 990)
            {
                int x = side + name.Width + gap, room = first - gap - x;
                Size says = message.Needs(room);
                int high = Math.Max(Px(46), Math.Max(says.Height, button.Height) + 2 * edge);
                if (place)
                {
                    label.SetBounds(side, (high - name.Height) / 2, name.Width, name.Height);
                    message.SetBounds(x, (high - says.Height) / 2, room, says.Height);
                    sound.SetBounds(first, (high - quiet.Height) / 2, quiet.Width, quiet.Height);
                    details.SetBounds(wide - side - button.Width, (high - button.Height) / 2, button.Width, button.Height);
                }
                return high;
            }
            name = label.Needs(Math.Max(Px(60), first - gap - side));
            Size below = message.Needs(wide - 2 * side);
            int row = Math.Max(name.Height, button.Height);
            if (place)
            {
                label.SetBounds(side, edge + (row - name.Height) / 2, name.Width, name.Height);
                sound.SetBounds(first, edge + (row - quiet.Height) / 2, quiet.Width, quiet.Height);
                details.SetBounds(wide - side - button.Width, edge + (row - button.Height) / 2, button.Width, button.Height);
                message.SetBounds(side, edge + row + Px(2), wide - 2 * side, below.Height);
            }
            return edge + row + Px(2) + below.Height + Px(10);
        }

        private int Body(int wide, bool place)
        {
            int side = Px(wide * 96f / DeviceDpi >= 500 ? 20 : 12), y = Px(14), room = Math.Min(wide - 2 * side, Px(680)), up = place ? info.AutoScrollPosition.Y : 0;
            void Put(Control one, Size size, int x, int after)
            {
                if (place) one.SetBounds(x, y + up, size.Width, size.Height);
                y += after;
            }
            foreach (Words one in new[] { heading, explains })
            {
                Size size = one.Needs(room);
                Put(one, new Size(room, size.Height), side, size.Height + Px(6));
            }
            if (place)
            {
                reset.Visible = !asking;
                warning.Visible = cancel.Visible = confirm.Visible = asking;
                result.Visible = result.Text != "";
            }
            y += Px(6);
            if (asking)
            {
                Size says = warning.Needs(room), no = cancel.Needs(), yes = confirm.Needs();
                Put(warning, new Size(room, says.Height), side, says.Height + Px(10));
                Put(cancel, no, side, 0);
                Put(confirm, yes, side + no.Width + Px(10), Math.Max(no.Height, yes.Height) + Px(6));
            }
            else Put(reset, reset.Needs(), side, reset.Needs().Height + Px(6));
            if (result.Text != "")
            {
                Size says = result.Needs(room);
                Put(result, new Size(room, says.Height), side, says.Height + Px(4));
            }
            return y + Px(10);
        }

        protected override void OnPaint(PaintEventArgs args)
        {
            base.OnPaint(args);
            using (var pen = new Pen(Line, Math.Max(1, Px(1)))) args.Graphics.DrawLine(pen, 0, 0, Width, 0);
        }

        protected override void OnDpiChangedAfterParent(EventArgs e)
        {
            base.OnDpiChangedAfterParent(e);
            foreach (Control one in Controls.Cast<Control>().Concat(info.Controls.Cast<Control>())) one.Font = Letters(one is Words words && words.Bold || one is Press, DeviceDpi);
            Shape();
        }

        public static Font Letters(bool bold, int dpi) => new Font(bold ? "Segoe UI Semibold" : "Segoe UI", 14.6f * dpi / 96f, FontStyle.Regular, GraphicsUnit.Pixel);

#if TRIAL
        public Dictionary<string, object> Seen()
        {
            var all = new List<object>();
            foreach (Control one in new Control[] { label, message, sound, details, heading, explains, reset, warning, cancel, confirm, result })
            {
                var at = RectangleToClient(one.Parent.RectangleToScreen(one.Bounds));
                Size needs = one is Words words ? words.Needs(one.Width) : ((Press)one).Needs();
                all.Add(new Dictionary<string, object>
                {
                    ["text"] = one.Text, ["name"] = one.AccessibilityObject.Name, ["role"] = one.AccessibilityObject.Role.ToString(), ["state"] = one.AccessibilityObject.State.ToString(),
                    ["shown"] = one.Visible, ["focus"] = one.Focused || FindForm().ActiveControl == one, ["box"] = new List<object> { at.X, at.Y, at.Width, at.Height },
                    ["needs"] = new List<object> { needs.Width, needs.Height }, ["ink"] = ColorTranslator.ToHtml(one.ForeColor), ["ground"] = ColorTranslator.ToHtml(one is Press ? one.BackColor : one.Parent.BackColor),
                    ["handle"] = one.Handle.ToInt64(),
                });
            }
            return new Dictionary<string, object> { ["open"] = IsOpen, ["asking"] = asking, ["size"] = new List<object> { Width, Height }, ["dpi"] = DeviceDpi, ["parts"] = all, ["scrolls"] = info.VerticalScroll.Visible };
        }
#endif

        /// <summary>A panel that does not jump when a button in it gets the focus and is in sight.</summary>
        private sealed class Still : Panel
        {
            protected override Point ScrollToControl(Control one) => DisplayRectangle.Location.Y + one.Top >= 0 && one.Bottom <= ClientSize.Height && one.Top >= 0 ? DisplayRectangle.Location : base.ScrollToControl(one);
        }

        /// <summary>Text that wraps, and says how high it is.</summary>
        private sealed class Words : Control
        {
            private const TextFormatFlags How = TextFormatFlags.WordBreak | TextFormatFlags.NoPrefix | TextFormatFlags.TextBoxControl;
            public readonly bool Bold;
            public bool Icon;

            public Words(string text, Color ink, bool bold)
            {
                SetStyle(ControlStyles.Selectable, false);
                SetStyle(ControlStyles.OptimizedDoubleBuffer | ControlStyles.AllPaintingInWmPaint | ControlStyles.UserPaint | ControlStyles.ResizeRedraw | ControlStyles.SupportsTransparentBackColor, true);
                BackColor = Color.Transparent;
                Bold = bold;
                ForeColor = ink;
                TabStop = false;
                AccessibleRole = AccessibleRole.StaticText;
                Font = Letters(bold, DeviceDpi);
                Text = text;
            }

            private int Left_ => Icon ? (int)(32 * DeviceDpi / 96f) : 0;

            public Size Needs(int wide)
            {
                if (Text == "") return Size.Empty;
                Size size = TextRenderer.MeasureText(Text, Font, new Size(wide == int.MaxValue ? wide : Math.Max(10, wide - Left_), int.MaxValue), How);
                return new Size(size.Width + Left_, Math.Max(size.Height, Icon ? (int)(24 * DeviceDpi / 96f) : 0));
            }

            protected override void OnTextChanged(EventArgs e)
            {
                base.OnTextChanged(e);
                Invalidate();
            }

            protected override void OnPaint(PaintEventArgs args)
            {
                TextRenderer.DrawText(args.Graphics, Text, Font, new Rectangle(Left_, 0, Width - Left_, Height), ForeColor, How | (Icon ? TextFormatFlags.VerticalCenter : 0));
                if (!Icon) return;
                float part = DeviceDpi / 96f, top = (Height - 23 * part) / 2;
                args.Graphics.SmoothingMode = SmoothingMode.AntiAlias;
                args.Graphics.TranslateTransform(0, top);
                args.Graphics.ScaleTransform(part * 23 / 24, part * 23 / 24);
                using (var pen = new Pen(Mint, 1.7f))
                using (var ground = new SolidBrush(Parent.BackColor))
                    foreach (var (x, y) in new[] { (2f, 3f), (7f, 7f) })
                        using (var path = Round(x, y, 15, 14, 2.6f)) { args.Graphics.FillPath(ground, path); args.Graphics.DrawPath(pen, path); }
            }
        }

        private static GraphicsPath Round(float x, float y, float wide, float high, float corner)
        {
            var path = new GraphicsPath();
            float d = corner * 2;
            path.AddArc(x, y, d, d, 180, 90);
            path.AddArc(x + wide - d, y, d, d, 270, 90);
            path.AddArc(x + wide - d, y + high - d, d, d, 0, 90);
            path.AddArc(x, y + high - d, d, d, 90, 90);
            path.CloseFigure();
            return path;
        }

        /// <summary>A real button, so a screen reader and the keyboard know it. Only its look is ours.</summary>
        private sealed class Press : Button
        {
            private readonly Color edge;
            private bool open;
            public bool Arrow;

            public bool Open
            {
                get => open;
                set { open = value; Invalidate(); AccessibilityNotifyClients(AccessibleEvents.StateChange, -1); }
            }

            public Press(string text, Color ink, Color ground, Color edge = default)
            {
                Text = text;
                AccessibleName = text;
                ForeColor = ink;
                BackColor = ground;
                this.edge = edge;
                Font = Letters(true, DeviceDpi);
                FlatStyle = FlatStyle.Flat;
                FlatAppearance.BorderSize = 0;
                UseMnemonic = false;
                SetStyle(ControlStyles.UserPaint | ControlStyles.AllPaintingInWmPaint | ControlStyles.OptimizedDoubleBuffer, true);
            }

            public Size Needs()
            {
                Size words = TextRenderer.MeasureText(Text, Font, Size.Empty, TextFormatFlags.NoPrefix);
                float part = DeviceDpi / 96f;
                return new Size(words.Width + (int)((Arrow ? 34 : 20) * part), Math.Max(words.Height + (int)(8 * part), (int)(34 * part)));
            }

            protected override void OnPaint(PaintEventArgs args)
            {
                float part = DeviceDpi / 96f;
                var g = args.Graphics;
                g.Clear(Parent.BackColor);
                g.SmoothingMode = SmoothingMode.AntiAlias;
                bool under = ClientRectangle.Contains(PointToClient(MousePosition)) && Enabled;
                Color ground = under && !Plain ? ControlPaint.Light(BackColor, 0.25f) : BackColor;
                using (var path = Round(1.5f * part, 1.5f * part, Width - 3 * part - 1, Height - 3 * part - 1, 5 * part))
                {
                    using (var brush = new SolidBrush(ground)) g.FillPath(brush, path);
                    if (Focused) using (var pen = new Pen(Plain ? SystemColors.Highlight : Mint, 2 * part)) g.DrawPath(pen, path);
                    else if (edge != default) using (var pen = new Pen(edge, part)) g.DrawPath(pen, path);
                }
                var words = new Rectangle(0, 0, Width - (int)(Arrow ? 16 * part : 0), Height);
                TextRenderer.DrawText(g, Text, Font, words, ForeColor, TextFormatFlags.HorizontalCenter | TextFormatFlags.VerticalCenter | TextFormatFlags.NoPrefix);
                if (!Arrow) return;
                float x = Width - 22 * part, y = Height / 2f + (open ? 2 : -2) * part, down = (open ? -5 : 5) * part;
                using (var pen = new Pen(ForeColor, 1.8f * part) { StartCap = LineCap.Round, EndCap = LineCap.Round, LineJoin = LineJoin.Round })
                    g.DrawLines(pen, new[] { new PointF(x, y), new PointF(x + 5 * part, y + down), new PointF(x + 10 * part, y) });
            }

            protected override AccessibleObject CreateAccessibilityInstance() => new Says(this);

            private sealed class Says : ButtonBaseAccessibleObject
            {
                private readonly Press its;
                public Says(Press its) : base(its) { this.its = its; }
                public override AccessibleStates State => base.State | (its.Arrow ? its.open ? AccessibleStates.Expanded : AccessibleStates.Collapsed : 0);
            }
        }
    }
}
