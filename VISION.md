# SpoolUp vision

**SpoolUp gives your AI agent the tools to help you 3D print through conversation, from getting your printer online to letting you know when the print is finished.**

SpoolUp is a Model Context Protocol (MCP) server that connects your agent to your printer and printing software. You and your agent decide what to make and how to print it. SpoolUp provides the tools to carry out those decisions and interactive components to preview the work and monitor the print without switching between apps.

## The experience we want

> Can you help me get my printer online?

Your agent checks what’s already connected. If you’re starting with a new Raspberry Pi, it sets up OctoPrint and walks you through the physical steps. If your printer is already online, it checks the connection and picks up from there.

> Find me a World Cup trophy. Make it four inches tall and use the yellow PLA I have loaded.

Your agent finds a model and prepares it with your slicer. You rotate the preview on a virtual copy of your print bed, inspect the layers and compare print time and filament use before choosing a version.

> Print this one and let me know when it’s done.

Your agent prepares the slice and uploads the file. You inspect the exact print in Preview and press **Start print**. A live Print card opens below the preview when SpoolUp observes the matching job. Ask “How’s it going?” and you see progress, temperatures, time remaining and a camera view when available. Your agent follows the job and lets you know when the printer confirms completion or when something needs your attention.

## Principles

- **Make setup quick.** Aim for one install. Discover what already works and configure only what’s missing.
- **Let the maker choose how much to delegate.** The agent can handle preparation through verified upload. The maker starts each physical print in Preview. SpoolUp carries out that decision within the permissions of the host and printer. Avoid asking twice for the same choice.
- **Make the machine understandable.** Show the evidence behind an answer. Distinguish a request the printer accepted from work it actually performed. Say when the outcome is unknown.
- **Design components around decisions.** Let people inspect a highlighted toolpath to understand a warning or zoom in on the first layer to check adhesion. Keep routine reads quiet. Preserve earlier previews for comparison in the conversation, without a separate project database.
- **Keep access local and private.** Protect credentials and camera feeds. A maker should be able to use their printer without exposing it to the public internet.
- **Work with the tools people own.** Start with OctoPrint. Grow across printers, slicers and agents by discovering what each supports. Leave slicing, job management and machine control with the software that already does them.

## How we choose what to build

Build tools that let the agent act or verify a result. Add interactive components when seeing the work helps the maker decide what to do next. If the agent can already do the work well with an existing tool, help it reach that tool and keep SpoolUp small.

The [MCP product requirements](PRD-MCP.md) turn the trophy conversation into our first end-to-end test.
