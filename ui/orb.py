#!/usr/bin/env python
"""
ui/orb.py
─────────
A floating, frameless, transparent desktop assistant orb for Jarvis.
Communicates with the NiceGUI host over standard input (status updates)
and standard HTTP requests (actions).
"""

import os
import sys
import json
import math
import time
import threading
import tkinter as tk
import urllib.request
import urllib.error

# Configs
WINDOW_SIZE = 140
CENTER_X = WINDOW_SIZE // 2
CENTER_Y = 60
BG_COLOR = "#010101"  # Transparent color key
ACCENT_BLUE = "#5b6ef5"
ACCENT_RED = "#ef4444"
ACCENT_PURPLE = "#8b5cf6"
ACCENT_AMBER = "#f59e0b"
ACCENT_GREEN = "#10b981"
TEXT_COLOR = "#e2e8f0"

class DesktopOrb:
    def __init__(self, root):
        self.root = root
        self.root.title("Jarvis Orb")
        
        # Frameless window
        self.root.overrideredirect(True)
        # Always on top
        self.root.attributes("-topmost", True)
        
        # Transparency on Windows
        self.root.config(bg=BG_COLOR)
        try:
            self.root.wm_attributes("-transparentcolor", BG_COLOR)
        except Exception:
            # Fallback for non-Windows platforms
            pass
            
        # Canvas
        self.canvas = tk.Canvas(
            self.root,
            width=WINDOW_SIZE,
            height=WINDOW_SIZE,
            bg=BG_COLOR,
            highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.config(cursor="hand2")
        
        # State variables
        self.state = "listening"  # listening, recording, thinking, speaking
        self.display_text = "Ready"
        self.frame_count = 0
        
        # Drag mechanics state
        self._drag_start_x = 0
        self._drag_start_y = 0
        self._drag_start_global_x = 0
        self._drag_start_global_y = 0
        self._press_time = 0
        self._moved = False
        
        # Settings file path
        self.settings_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "data"))
        self.settings_path = os.path.join(self.settings_dir, "orb_settings.json")
        
        # Load and set geometry
        self.load_position()
        
        # Mouse bindings for dragging & clicking
        self.canvas.bind("<Button-1>", self.on_press)
        self.canvas.bind("<B1-Motion>", self.on_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_release)
        self.canvas.bind("<Double-Button-1>", self.on_double_click)
        self.canvas.bind("<Button-3>", self.show_context_menu)
        
        # Context Menu
        self.menu = tk.Menu(
            self.root,
            tearoff=0,
            bg="#111827",
            fg="#f0f4ff",
            activebackground="#5b6ef5",
            activeforeground="#ffffff",
            bd=1
        )
        self.menu.add_command(label="Open Dashboard", command=self.action_dashboard)
        self.menu.add_command(label="Toggle Listen", command=self.action_listen)
        self.menu.add_separator()
        self.menu.add_command(label="Reset Position", command=self.reset_position)
        self.menu.add_command(label="Close Orb", command=self.root.destroy)
        self.menu.add_separator()
        self.menu.add_command(label="Exit Jarvis", command=self.action_exit)
        
        # Start reading stdin in background
        self.running = True
        self.input_thread = threading.Thread(target=self.read_stdin, daemon=True)
        self.input_thread.start()
        
        # Start animation loop
        self.animate()
        
    def load_position(self):
        """Load coordinates from settings file or default to bottom-right corner."""
        try:
            os.makedirs(self.settings_dir, exist_ok=True)
            if os.path.exists(self.settings_path):
                with open(self.settings_path, "r") as f:
                    coords = json.load(f)
                    x, y = coords.get("x"), coords.get("y")
                    # Bounds check to make sure it's not offscreen
                    screen_w = self.root.winfo_screenwidth()
                    screen_h = self.root.winfo_screenheight()
                    if -3000 <= x <= screen_w + 3000 and -3000 <= y <= screen_h + 3000:
                        self.root.geometry(f"+{x}+{y}")
                        return
        except Exception:
            pass
            
        # Default position
        self.reset_position()
        
    def save_position(self):
        """Save current window coordinates."""
        try:
            os.makedirs(self.settings_dir, exist_ok=True)
            coords = {
                "x": self.root.winfo_x(),
                "y": self.root.winfo_y()
            }
            with open(self.settings_path, "w") as f:
                json.dump(coords, f)
        except Exception:
            pass
            
    def reset_position(self):
        """Center bottom right offset on primary screen."""
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        default_x = screen_w - WINDOW_SIZE - 40
        default_y = screen_h - WINDOW_SIZE - 80
        self.root.geometry(f"+{default_x}+{default_y}")
        self.save_position()

    # Drag & Click handlers
    def on_press(self, event):
        self._drag_start_x = event.x
        self._drag_start_y = event.y
        self._drag_start_global_x = event.x_root
        self._drag_start_global_y = event.y_root
        self._press_time = time.time()
        self._moved = False
        
    def on_drag(self, event):
        dx = abs(event.x_root - self._drag_start_global_x)
        dy = abs(event.y_root - self._drag_start_global_y)
        if dx > 3 or dy > 3:
            self._moved = True
        x = self.root.winfo_x() + event.x - self._drag_start_x
        y = self.root.winfo_y() + event.y - self._drag_start_y
        self.root.geometry(f"+{x}+{y}")
        
    def on_release(self, event):
        if not self._moved and (time.time() - self._press_time) < 0.3:
            self.action_click()
        else:
            self.save_position()
            
    def on_double_click(self, event):
        self.action_dashboard()
        
    def show_context_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    # Remote actions
    def send_action(self, action):
        """Send action parameter via HTTP to the local NiceGUI app."""
        def task():
            try:
                url = f"http://localhost:8080/api/orb/action?action={action}"
                urllib.request.urlopen(url, timeout=1.5)
            except urllib.error.URLError:
                # Fallback to local port 8000 if 8080 fails
                try:
                    url = f"http://127.0.0.1:8000/api/orb/action?action={action}"
                    urllib.request.urlopen(url, timeout=1.5)
                except Exception:
                    pass
            except Exception:
                pass
        threading.Thread(target=task, daemon=True).start()

    def action_click(self):
        self.send_action("click")
        
    def action_listen(self):
        self.send_action("listen")
        
    def action_dashboard(self):
        import webbrowser
        webbrowser.open("http://localhost:8080")
        
    def action_exit(self):
        self.send_action("exit")
        self.root.destroy()

    # Stdin reader
    def read_stdin(self):
        while self.running:
            try:
                line = sys.stdin.readline()
                if not line:
                    # EOF, parent closed connection
                    self.root.after(0, self.root.destroy)
                    break
                text = line.strip()
                self.root.after(0, lambda t=text: self.update_state_from_text(t))
            except Exception:
                break
                
    def update_state_from_text(self, text):
        text_lower = text.lower()
        if "recording" in text_lower:
            self.state = "recording"
            self.display_text = "Listening..."
        elif "speaking" in text_lower:
            self.state = "speaking"
            self.display_text = "Speaking..."
        elif "thinking" in text_lower or "transcribing" in text_lower:
            self.state = "thinking"
            self.display_text = "Thinking..."
        else:
            self.state = "listening"
            self.display_text = "Ready"

    # Color blender
    def blend_colors(self, hex1, hex2, factor):
        r1, g1, b1 = int(hex1[1:3], 16), int(hex1[3:5], 16), int(hex1[5:7], 16)
        r2, g2, b2 = int(hex2[1:3], 16), int(hex2[3:5], 16), int(hex2[5:7], 16)
        r = int(r1 + (r2 - r1) * factor)
        g = int(g1 + (g2 - g1) * factor)
        b = int(b1 + (b2 - b1) * factor)
        return f"#{r:02x}{g:02x}{b:02x}"

    # Draw loop (30 FPS)
    def animate(self):
        self.frame_count += 1
        self.canvas.delete("all")
        
        # State-specific drawing
        if self.state == "listening":
            self.draw_listening()
        elif self.state == "recording":
            self.draw_recording()
        elif self.state == "thinking":
            self.draw_thinking()
        elif self.state == "speaking":
            self.draw_speaking()
            
        # Draw status text
        self.canvas.create_text(
            CENTER_X,
            CENTER_Y + 50,
            text=self.display_text,
            fill=TEXT_COLOR,
            font=("Arial", 8, "bold"),
            justify="center"
        )
        
        self.root.after(33, self.animate)

    def draw_listening(self):
        # Pulse base circle
        pulse = math.sin(self.frame_count * 0.08)
        radius = 28 + 3 * pulse
        
        # Central blue glowing circle
        self.canvas.create_oval(
            CENTER_X - radius, CENTER_Y - radius,
            CENTER_X + radius, CENTER_Y + radius,
            fill=ACCENT_BLUE, outline="", width=0
        )
        # Inner accent light circle
        inner_r = radius * 0.7
        self.canvas.create_oval(
            CENTER_X - inner_r, CENTER_Y - inner_r,
            CENTER_X + inner_r, CENTER_Y + inner_r,
            fill="#8ba4f9", outline="", width=0
        )
        
        # Slow spinning outer dash rings
        rot = self.frame_count * 1.5
        self.canvas.create_arc(
            CENTER_X - 38, CENTER_Y - 38,
            CENTER_X + 38, CENTER_Y + 38,
            start=rot, extent=80,
            style="arc", outline=ACCENT_BLUE, width=2
        )
        self.canvas.create_arc(
            CENTER_X - 38, CENTER_Y - 38,
            CENTER_X + 38, CENTER_Y + 38,
            start=rot + 180, extent=80,
            style="arc", outline=ACCENT_BLUE, width=2
        )

    def draw_recording(self):
        # Pulsing base red circle
        pulse = math.sin(self.frame_count * 0.2)
        radius = 28 + 4 * pulse
        
        # Ripple sound wave rings
        ripple1_factor = (self.frame_count % 30) / 30.0
        ripple1_radius = 28 + ripple1_factor * 26
        ripple1_color = self.blend_colors(ACCENT_RED, BG_COLOR, ripple1_factor)
        self.canvas.create_oval(
            CENTER_X - ripple1_radius, CENTER_Y - ripple1_radius,
            CENTER_X + ripple1_radius, CENTER_Y + ripple1_radius,
            fill="", outline=ripple1_color, width=2
        )
        
        ripple2_factor = ((self.frame_count + 15) % 30) / 30.0
        ripple2_radius = 28 + ripple2_factor * 26
        ripple2_color = self.blend_colors(ACCENT_RED, BG_COLOR, ripple2_factor)
        self.canvas.create_oval(
            CENTER_X - ripple2_radius, CENTER_Y - ripple2_radius,
            CENTER_X + ripple2_radius, CENTER_Y + ripple2_radius,
            fill="", outline=ripple2_color, width=2
        )
        
        # Center red orb
        self.canvas.create_oval(
            CENTER_X - radius, CENTER_Y - radius,
            CENTER_X + radius, CENTER_Y + radius,
            fill=ACCENT_RED, outline="", width=0
        )
        # Core yellow/orange glow
        inner_r = radius * 0.6
        self.canvas.create_oval(
            CENTER_X - inner_r, CENTER_Y - inner_r,
            CENTER_X + inner_r, CENTER_Y + inner_r,
            fill="#fca5a5", outline="", width=0
        )

    def draw_thinking(self):
        # Medium pulsing purple circle
        pulse = math.sin(self.frame_count * 0.1)
        radius = 28 + 2 * pulse
        
        # Outer spinning amber loader
        rot_amber = self.frame_count * 4.5
        self.canvas.create_arc(
            CENTER_X - 39, CENTER_Y - 39,
            CENTER_X + 39, CENTER_Y + 39,
            start=rot_amber, extent=100,
            style="arc", outline=ACCENT_AMBER, width=2.5
        )
        
        # Inner spinning purple loader (opposite direction)
        rot_purple = -self.frame_count * 3
        self.canvas.create_arc(
            CENTER_X - 33, CENTER_Y - 33,
            CENTER_X + 33, CENTER_Y + 33,
            start=rot_purple, extent=140,
            style="arc", outline=ACCENT_PURPLE, width=1.5
        )
        
        # Purple central circle
        self.canvas.create_oval(
            CENTER_X - radius, CENTER_Y - radius,
            CENTER_X + radius, CENTER_Y + radius,
            fill=ACCENT_PURPLE, outline="", width=0
        )
        
        # Glowing inner core
        inner_r = radius * 0.6
        self.canvas.create_oval(
            CENTER_X - inner_r, CENTER_Y - inner_r,
            CENTER_X + inner_r, CENTER_Y + inner_r,
            fill="#c084fc", outline="", width=0
        )

    def draw_speaking(self):
        # Speech pulse
        pulse = abs(math.sin(self.frame_count * 0.25))
        radius = 26 + 6 * pulse
        
        # Central green circle
        self.canvas.create_oval(
            CENTER_X - radius, CENTER_Y - radius,
            CENTER_X + radius, CENTER_Y + radius,
            fill=ACCENT_GREEN, outline="", width=0
        )
        # Core glowing circle
        inner_r = radius * 0.6
        self.canvas.create_oval(
            CENTER_X - inner_r, CENTER_Y - inner_r,
            CENTER_X + inner_r, CENTER_Y + inner_r,
            fill="#86efac", outline="", width=0
        )
        
        # Draw 4 visualizer lines in center (voice wave simulation)
        w_offset = 12
        spacing = 6
        h1 = 4 + 14 * abs(math.sin(self.frame_count * 0.2))
        h2 = 4 + 18 * abs(math.sin(self.frame_count * 0.35 + 1.0))
        h3 = 4 + 16 * abs(math.sin(self.frame_count * 0.15 + 2.0))
        h4 = 4 + 10 * abs(math.sin(self.frame_count * 0.45 + 3.0))
        
        heights = [h1, h2, h3, h4]
        for i, h in enumerate(heights):
            x = CENTER_X - w_offset + i * spacing
            self.canvas.create_line(
                x, CENTER_Y - h/2,
                x, CENTER_Y + h/2,
                fill="#ffffff", width=2.5, capstyle="round"
            )

def main():
    root = tk.Tk()
    app = DesktopOrb(root)
    root.mainloop()

if __name__ == "__main__":
    main()
