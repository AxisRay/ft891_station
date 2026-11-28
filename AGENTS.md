# User constraints

- Do not test against the real FT-891 or other connected radio hardware. Use simulated serial ports and isolated offline tests without hardware device mappings.
- Do not adjust LCD contrast without the user's explicit permission. Automatic lighting controls must never send a DA set command or write menu EX0201. DA read queries are allowed.
- Brightness restoration must exclude LCD contrast, including when loading legacy saved settings.

# UI design rules

- Keep alignment, spacing, dimensions, typography, colors, borders, and interaction states consistent across the UI, including desktop and mobile layouts.
- Align related panels and controls, use consistent spacing, and prevent text wrapping, overflow, or overlap from breaking the layout.
- Reuse shared components and styles for similar UI elements whenever possible. Prefer updating a shared style over adding isolated overrides or duplicating styling.
