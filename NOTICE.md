# FormFusion references

## Reference projects

1. [imranduratbegovic/fusion-mcp](https://github.com/imranduratbegovic/fusion-mcp) — Fusion add-in communication, CAD operations and assembly workflows.
2. [theneoai/fusion360-expert](https://github.com/theneoai/awesome-skills/tree/main/skills/tool/cad/fusion360-expert) — parametric design guidance, manufacturing considerations and Fusion-led collaboration with other software (section 11).
3. [sixtysevenlf/dsh-blender-plugin (DSH × Blender)](https://github.com/sixtysevenlf/dsh-blender-plugin) — a design reference for local gateway communication, session ownership, viewport feedback and visual verification. See the [development roadmap](docs/roadmap.md). FormFusion does not require DSH or its Blender add-on.

The first two projects identify MIT terms in their upstream materials. No upstream source tree or Autodesk API definitions are bundled.

## Design review references

The optional CNC screening profile uses selected numerical checks from 铨洲智造设计建议, CNC 智能制造打样, August 2026 edition, pp. 1 and 8. The manufacturing notes also draw on [铨洲铨小妹’s CNC design video](https://www.bilibili.com/video/BV1wJ4m1L7fh/) and on the FDM calibration and part-design discussion in 3D 打印食谱 V4.3, pp. 12 and 15–16. The source files, illustrations and transcripts are not distributed. These references are process-specific guidance. Confirm supplier capability and validate the actual part.

The mechanism guides draw on three works by 金子旭. [Structural design](skills/fusion-design/references/structural-design.md) uses the requirements, load paths and section comparisons in 《结构设计的思维逻辑》 (v1.0, pp. 2–9). [Transmission selection](skills/fusion-design/references/transmission.md) covers the drive types, lubrication, couplings and shaft retention discussed in 《传动机构简述》 (2020-04-24, pp. 1–40). [Lightweight design](skills/fusion-design/references/lightweighting.md) adapts the assembly simplification, cutout layout and manufacturing considerations in 《轻量化设计指南》 (v1.0, pp. 2–14). The original PDFs and illustrations are not included. The numerical examples are illustrative. The competition robotics examples do not define universal design limits.

## Design workflow sources

The architecture guide draws on Autodesk’s [design modes](https://www.autodesk.com/products/fusion-360/blog/intent-driven-design-autodesk-fusion/), [performance FAQ](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Autodesk-Fusion-performance-FAQ.html) and [Autodesk University course on large assemblies](https://www.autodesk.com/autodesk-university/class/Thinking-BIG-Fusion-360-end-end-tool-heavyweight-assemblies-2022). Component ownership follows the [Fusion forum discussion of Rule #1](https://forums.autodesk.com/t5/fusion-design-validate-document/fusion-r-u-l-e-1-and-2/td-p/6581749). The thresholds used for reviews are advisory.

For assembly behavior, see [Ground to Parent](https://help.autodesk.com/cloudhelp/ENU/Fusion-Assemble/files/ASM-GROUND-TO-PARENT.htm), [Edit In Place](https://help.autodesk.com/cloudhelp/ENU/Fusion-Assemble/files/ASM-EDIT-IN-PLACE.htm) and [assembly context synchronization](https://help.autodesk.com/cloudhelp/ENU/Fusion-Assemble/files/ASM-SYNC-ASSEMBLY-CONTEXT.htm). FormFusion leaves constraint creation in the UI while the [assembly constraint API](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/files/fusion_AssemblyConstraintSet.htm) is in preview.

## Official documentation

See [Autodesk Fusion MCPs](https://help.autodesk.com/cloudhelp/ENU/Fusion-MCP/files/FMCP-OVERVIEW.htm), [desktop connection](https://help.autodesk.com/cloudhelp/ENU/ADSKMCP-FusionDesktopMcp/files/ADSKMCP_FusionDesktopMcp_connecting_to_the_fusion_mcp_server_html.html), [Fusion API](https://help.autodesk.com/cloudhelp/ENU/Fusion-360-API/), [MCP](https://modelcontextprotocol.io/specification/latest) and [Agent Skills](https://agentskills.io/specification). Autodesk Fusion belongs to Autodesk. This project is independent and does not imply endorsement. Dependencies retain their own licenses.
