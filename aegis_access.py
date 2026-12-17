"""Keyboard stops and optional Hindi workspace labels. Data remains language-neutral."""

import tkinter as tk
import customtkinter as ctk
import ctypes

HINDI = {
    "01   Workspace": "01   कार्यक्षेत्र",
    "02   Rules": "02   नियम",
    "03   Recovery": "03   पुनर्स्थापना",
    "04   Preferences": "04   प्राथमिकताएँ",
    "FILE ORGANIZER": "फ़ाइल आयोजक",
    "Choose a folder": "फ़ोल्डर चुनें",
    "Choose a folder to begin": "शुरू करने के लिए फ़ोल्डर चुनें",
    "Change folder": "फ़ोल्डर बदलें",
    "Selected folder": "चुना हुआ फ़ोल्डर",
    "No folder selected": "कोई फ़ोल्डर नहीं चुना",
    "Analyze folder": "विश्लेषण करें",
    "Refresh preview": "फिर से जाँचें",
    "Show settings": "सेटिंग दिखाएँ",
    "Hide settings": "सेटिंग छिपाएँ",
    "Organization preview": "प्रस्तावित बदलाव",
    "Organization results": "परिणाम",
    "Organization settings": "व्यवस्था की सेटिंग",
    "What to organize": "क्या व्यवस्थित करें",
    "Organize by": "वर्गीकरण का आधार",
    "Search": "खोजें",
    "Clear": "हटाएँ",
    "Details / edit": "विवरण / बदलें",
    "Use": "चुनें",
    "File / folder name": "फ़ाइल / फ़ोल्डर का नाम",
    "Destination folder": "गंतव्य फ़ोल्डर",
    "Size": "आकार",
    "Review": "स्थिति",
    "Include page": "पृष्ठ शामिल करें",
    "Exclude page": "पृष्ठ छोड़ें",
    "Previous": "पिछला",
    "Next": "अगला",
    "Undo latest": "पिछला कार्य पलटें",
    "Organize items": "व्यवस्थित करें",
    "Export preview CSV": "CSV निर्यात करें",
    "Save plan": "योजना सहेजें",
    "Resume plan": "योजना खोलें",
    "Watch folder": "निगरानी करें",
    "Stop watching": "निगरानी रोकें",
    "Preferences": "प्राथमिकताएँ",
    "Appearance": "स्वरूप",
    "Color theme": "रंग",
    "Recovery & activity": "पुनर्स्थापना और गतिविधि",
    "Available recovery sessions": "उपलब्ध सत्र",
    "Restore session": "वापस लाएँ",
    "Recent activity": "हाल की गतिविधि",
    "Refresh recovery sessions": "सत्र फिर से देखें",
    "Review destination": "गंतव्य की जाँच करें",
    "Destination folder name": "गंतव्य फ़ोल्डर का नाम",
    "Apply destination": "गंतव्य लागू करें",
    "Preview content": "सामग्री देखें",
    "Close": "बंद करें",
    "Cancel": "रद्द करें",
    "File rules": "फ़ाइल नियम",
    "New": "नया",
    "Delete": "हटाएँ",
    "Add rule": "नियम जोड़ें",
    "Update": "बदलें",
    "Remove": "हटाएँ",
    "Save & use": "सहेजें और लागू करें",
    "Extension": "एक्सटेंशन",
    "Name pattern": "नाम का पैटर्न",
    "Destination": "गंतव्य",
    "Preset name": "नियम समूह का नाम",
    "Disable rules": "नियम बंद करें",
    "Analysis rules": "विश्लेषण के नियम",
    "Save rules": "नियम सहेजें",
    "Original path": "मूल पथ",
    "Destination path": "गंतव्य पथ",
    "Files only": "केवल फ़ाइलें",
    "Folders only": "केवल फ़ोल्डर",
    "Files & folders": "फ़ाइलें और फ़ोल्डर",
    "File type": "फ़ाइल प्रकार",
    "By month": "महीने के अनुसार",
    "Smart sessions": "स्मार्ट समूह",
    "Gemini assisted": "Gemini सहायता",
    "All items": "सभी",
    "Duplicates": "डुप्लिकेट",
    "Excluded": "छोड़े गए",
    "Attention": "ध्यान दें",
    "Rule matches": "लागू नियम",
    "Topic categories": "विषय श्रेणियाँ",
    "Already organized for this task": "पहले से व्यवस्थित",
    "Nothing to move for this task": "कुछ भी स्थानांतरित नहीं करना है",
    "Organization complete": "व्यवस्था पूरी हुई",
    "Preview ready": "पूर्वावलोकन तैयार",
    "Ready": "तैयार",
    "Conflict": "टकराव",
    "Moved": "स्थानांतरित",
    "Duplicate": "डुप्लिकेट",
    "Review name": "नाम जाँचें",
}


def keyboard(widget, command, caption=None):
    """CTk normally routes input to mouse-only child canvases."""
    tk.Frame.configure(
        widget, takefocus=1, highlightthickness=0, highlightcolor="#E77D00"
    )
    for child in widget.winfo_children():
        if isinstance(child, (tk.Canvas, tk.Label)):
            child.configure(takefocus=0)

    def invoke(event):
        if widget.cget("state") != "disabled" and not event.state & 4:
            command()
        return "break"

    def focus(event):
        tk.Frame.configure(widget, highlightthickness=2)
        label = caption or widget.cget("text")
        if label:
            announce(widget, str(label))

    tk.Misc.bind(widget, "<Return>", invoke)
    tk.Misc.bind(widget, "<space>", invoke)
    tk.Misc.bind(widget, "<FocusIn>", focus)
    tk.Misc.bind(
        widget, "<FocusOut>", lambda e: tk.Frame.configure(widget, highlightthickness=0)
    )


def announce(widget, text):
    """Send a Windows UI Automation notification when assistive tech is listening."""
    try:
        uia = ctypes.windll.UIAutomationCore
        if not uia.UiaClientsAreListening():
            return
        ptr = ctypes.c_void_p()
        if (
            uia.UiaHostProviderFromHwnd(
                ctypes.c_void_p(widget.winfo_id()), ctypes.byref(ptr)
            )
            or not ptr
        ):
            return
        ole = ctypes.windll.oleaut32
        ole.SysAllocString.restype = ctypes.c_void_p
        message = ctypes.c_void_p(ole.SysAllocString(ctypes.c_wchar_p(text[:500])))
        try:
            uia.UiaRaiseNotificationEvent(ptr, 4, 3, message, None)
        finally:
            ole.SysFreeString(message)
            table = ctypes.cast(
                ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
            ).contents
            ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(ptr)
    except (OSError, AttributeError):
        pass


class Menu(ctk.CTkOptionMenu):
    """Keep program values stable while translating labels."""

    def __init__(self, master, values, command, translate, caption, **kwargs):
        self.translate = translate
        self.items = values
        super().__init__(
            master,
            values=[translate(v) for v in values],
            command=lambda value: command(self.original(value)),
            **kwargs
        )
        keyboard(self, self.popup, caption)
        tk.Misc.bind(self, "<Down>", lambda e: self.popup())

    def popup(self):
        if self.cget("state") != "disabled":
            self._open_dropdown_menu()

    def original(self, value):
        return next((v for v in self.items if self.translate(v) == value), value)

    def set(self, value):
        super().set(self.translate(value))

    def get(self):
        return self.original(super().get())

    def configure(self, **kwargs):
        if "values" in kwargs:
            self.items = kwargs["values"]
            kwargs["values"] = [self.translate(v) for v in self.items]
        super().configure(**kwargs)
