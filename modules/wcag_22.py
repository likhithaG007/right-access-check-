"""Structured W3C WCAG 2.2 Level A & Level AA rule catalogue and evaluator.

Covers all 55 applicable WCAG 2.2 Level A (31) and Level AA (24) success
criteria across Perceivable, Operable, Understandable, and Robust, plus metadata
for all 9 new WCAG 2.2 criteria (6 A/AA + 3 AAA) and obsolete 4.1.1 Parsing.
"""

import re
from bs4 import BeautifulSoup

from modules.contrast_checker import check_contrast


WCAG_STANDARD = "W3C WCAG 2.2"
OBSOLETE_CRITERIA = [
    {
        "wcag_id": "4.1.1",
        "name": "Parsing",
        "note": "Removed / marked obsolete in W3C WCAG 2.2; retained only as historical reference.",
    }
]

WCAG_22_AAA_ADDITIONS = [
    {
        "wcag_id": "2.4.12",
        "name": "Focus Not Obscured (Enhanced)",
        "principle": "Operable",
        "guideline": "2.4 Navigable",
        "level": "AAA",
        "is_wcag_22_new": True,
        "description": "No part of a focused user interface component may be hidden by author-created content.",
        "evaluation_method": "Manual keyboard navigation & visual inspection (Level AAA)",
        "status": "MANUAL_REVIEW",
        "automated_coverage": "Level AAA (Outside Level A/AA Scope)",
        "tested_automatically": False,
        "evidence": "Included for WCAG 2.2 9-criteria completeness; outside Level A/AA conformance target.",
        "affected_element": "",
        "recommended_correction": "Ensure sticky headers, banners, and overlays never overlap any part of a focused control.",
    },
    {
        "wcag_id": "2.4.13",
        "name": "Focus Appearance",
        "principle": "Operable",
        "guideline": "2.4 Navigable",
        "level": "AAA",
        "is_wcag_22_new": True,
        "description": "Keyboard focus indicator encloses the component with sufficient perimeter area and contrast.",
        "evaluation_method": "Manual focus ring geometry & contrast inspection (Level AAA)",
        "status": "MANUAL_REVIEW",
        "automated_coverage": "Level AAA (Outside Level A/AA Scope)",
        "tested_automatically": False,
        "evidence": "Included for WCAG 2.2 9-criteria completeness; outside Level A/AA conformance target.",
        "affected_element": "",
        "recommended_correction": "Style :focus-visible outlines with >= 2px perimeter thickness and >= 3:1 contrast change.",
    },
    {
        "wcag_id": "3.3.9",
        "name": "Accessible Authentication (Enhanced)",
        "principle": "Understandable",
        "guideline": "3.3 Input Assistance",
        "level": "AAA",
        "is_wcag_22_new": True,
        "description": "No cognitive function test is required for any authentication step unless an alternative or mechanism is provided without object/personal-content recognition exemptions.",
        "evaluation_method": "Manual authentication workflow inspection (Level AAA)",
        "status": "MANUAL_REVIEW",
        "automated_coverage": "Level AAA (Outside Level A/AA Scope)",
        "tested_automatically": False,
        "evidence": "Included for WCAG 2.2 9-criteria completeness; outside Level A/AA conformance target.",
        "affected_element": "",
        "recommended_correction": "Support password managers, passkeys/WebAuthn, or email/link sign-in without puzzles.",
    },
]

# Complete 55 active W3C WCAG 2.2 Level A & Level AA Success Criteria
WCAG_22_CATALOGUE = [
    # --- PRINCIPLE 1: PERCEIVABLE (20) ---
    {
        "wcag_id": "1.1.1", "name": "Non-text Content", "principle": "Perceivable",
        "guideline": "1.1 Text Alternatives", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "All non-text content presented to the user has a text alternative serving the equivalent purpose.",
        "recommended_correction": "Add meaningful alt attributes to informative images and alt='' only for decorative images.",
    },
    {
        "wcag_id": "1.2.1", "name": "Audio-only and Video-only (Prerecorded)", "principle": "Perceivable",
        "guideline": "1.2 Time-based Media", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Provide a text transcript or audio/video alternative for prerecorded audio-only or video-only media.",
        "recommended_correction": "Provide an accessible text transcript next to audio-only media or an audio/text track for silent video.",
    },
    {
        "wcag_id": "1.2.2", "name": "Captions (Prerecorded)", "principle": "Perceivable",
        "guideline": "1.2 Time-based Media", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Captions are provided for all prerecorded audio content in synchronized media.",
        "recommended_correction": "Include <track kind='captions'> with accurate synchronized captions on all video elements.",
    },
    {
        "wcag_id": "1.2.3", "name": "Audio Description or Media Alternative (Prerecorded)", "principle": "Perceivable",
        "guideline": "1.2 Time-based Media", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Provide an alternative for time-based media or audio description for prerecorded video content.",
        "recommended_correction": "Supply audio descriptions or a complete descriptive media transcript for prerecorded videos.",
    },
    {
        "wcag_id": "1.2.4", "name": "Captions (Live)", "principle": "Perceivable",
        "guideline": "1.2 Time-based Media", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Captions are provided for all live audio content in synchronized media.",
        "recommended_correction": "Provide real-time closed or open captions for any live broadcast or stream.",
    },
    {
        "wcag_id": "1.2.5", "name": "Audio Description (Prerecorded)", "principle": "Perceivable",
        "guideline": "1.2 Time-based Media", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Audio description is provided for all prerecorded video content in synchronized media.",
        "recommended_correction": "Add an audio description track explaining important visual details not conveyed by dialogue.",
    },
    {
        "wcag_id": "1.3.1", "name": "Info and Relationships", "principle": "Perceivable",
        "guideline": "1.3 Adaptable", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Information, structure, and relationships conveyed visually can be programmatically determined.",
        "recommended_correction": "Use proper semantic headings (<h1>-<h6> without skipping levels), <label>, <th> headers, and landmarks.",
    },
    {
        "wcag_id": "1.3.2", "name": "Meaningful Sequence", "principle": "Perceivable",
        "guideline": "1.3 Adaptable", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "When sequence affects meaning, a correct reading order can be programmatically determined.",
        "recommended_correction": "Ensure DOM order matches visual reading order and avoid positive tabindex attributes.",
    },
    {
        "wcag_id": "1.3.3", "name": "Sensory Characteristics", "principle": "Perceivable",
        "guideline": "1.3 Adaptable", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Instructions do not rely solely on sensory characteristics such as shape, size, location, or sound.",
        "recommended_correction": "Reference controls by clear text labels alongside any visual/spatial hints.",
    },
    {
        "wcag_id": "1.3.4", "name": "Orientation", "principle": "Perceivable",
        "guideline": "1.3 Adaptable", "level": "AA", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Content does not restrict its view and operation to a single display orientation unless essential.",
        "recommended_correction": "Ensure responsive styles work smoothly in both portrait and landscape orientations.",
    },
    {
        "wcag_id": "1.3.5", "name": "Identify Input Purpose", "principle": "Perceivable",
        "guideline": "1.3 Adaptable", "level": "AA", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "The purpose of each input field collecting user information can be programmatically determined.",
        "recommended_correction": "Add standard HTML autocomplete attributes (e.g., autocomplete='email', 'name', 'tel') on personal inputs.",
    },
    {
        "wcag_id": "1.4.1", "name": "Use of Color", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Color is not used as the only visual means of conveying information, action, or distinction.",
        "recommended_correction": "Pair color indicators with underlines, icons, patterns, or descriptive text labels.",
    },
    {
        "wcag_id": "1.4.2", "name": "Audio Control", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Audio that plays automatically for more than 3 seconds provides a mechanism to pause, stop, or mute.",
        "recommended_correction": "Avoid unmuted autoplay audio/video or provide prominent pause/mute controls.",
    },
    {
        "wcag_id": "1.4.3", "name": "Contrast (Minimum)", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "Visual presentation of normal text has a contrast ratio of at least 4.5:1 (3:1 for large text).",
        "recommended_correction": "Adjust foreground or background colors to meet >= 4.5:1 text contrast.",
    },
    {
        "wcag_id": "1.4.4", "name": "Resize Text", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Text can be resized without assistive technology up to 200 percent without loss of content or function.",
        "recommended_correction": "Remove user-scalable=no / maximum-scale=1 restrictions and use relative font units (rem/em).",
    },
    {
        "wcag_id": "1.4.5", "name": "Images of Text", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Use real styled text rather than images of text unless the visual presentation is essential.",
        "recommended_correction": "Replace banner or UI images containing embedded text with real HTML text styled with CSS.",
    },
    {
        "wcag_id": "1.4.10", "name": "Reflow", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Content can be presented without loss of information or two-dimensional scrolling at 320 CSS px width.",
        "recommended_correction": "Use responsive CSS flex/grid layouts and ensure viewport zooming is unrestricted.",
    },
    {
        "wcag_id": "1.4.11", "name": "Non-text Contrast", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "User interface components, focus indicators, and meaningful graphics have at least a 3:1 contrast ratio.",
        "recommended_correction": "Ensure borders of form controls, icons, and active/focus states reach >= 3:1 contrast.",
    },
    {
        "wcag_id": "1.4.12", "name": "Text Spacing", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "No loss of content or functionality occurs when line height, paragraph, letter, and word spacing are increased.",
        "recommended_correction": "Avoid fixed container heights with overflow: hidden around text blocks.",
    },
    {
        "wcag_id": "1.4.13", "name": "Content on Hover or Focus", "principle": "Perceivable",
        "guideline": "1.4 Distinguishable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Additional content revealed on hover or focus must be dismissible, hoverable, and persistent.",
        "recommended_correction": "Ensure tooltips/popovers stay visible when hovered and close with Escape.",
    },

    # --- PRINCIPLE 2: OPERABLE (20) ---
    {
        "wcag_id": "2.1.1", "name": "Keyboard", "principle": "Operable",
        "guideline": "2.1 Keyboard Accessible", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "All functionality of the content is operable through a keyboard interface.",
        "recommended_correction": "Use native <button> / <a> controls rather than clickable <div> or <span> elements.",
    },
    {
        "wcag_id": "2.1.2", "name": "No Keyboard Trap", "principle": "Operable",
        "guideline": "2.1 Keyboard Accessible", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Keyboard focus can be moved away from any component using only standard keyboard navigation.",
        "recommended_correction": "Verify modals, menus, and embedded widgets allow Tab/Escape exit without trapping focus.",
    },
    {
        "wcag_id": "2.1.4", "name": "Character Key Shortcuts", "principle": "Operable",
        "guideline": "2.1 Keyboard Accessible", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Single-character keyboard shortcuts can be turned off, remapped, or are active only on focus.",
        "recommended_correction": "Allow disabling/remapping single-key shortcuts or pair them with modifier keys.",
    },
    {
        "wcag_id": "2.2.1", "name": "Timing Adjustable", "principle": "Operable",
        "guideline": "2.2 Enough Time", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Users can turn off, adjust, or extend time limits unless an exception applies.",
        "recommended_correction": "Remove automatic <meta http-equiv='refresh'> redirects and warn before session expiry.",
    },
    {
        "wcag_id": "2.2.2", "name": "Pause, Stop, Hide", "principle": "Operable",
        "guideline": "2.2 Enough Time", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Moving, blinking, scrolling, or auto-updating content lasting > 5 seconds can be paused, stopped, or hidden.",
        "recommended_correction": "Remove <marquee>/<blink> elements and add pause/stop controls to carousels or animations.",
    },
    {
        "wcag_id": "2.3.1", "name": "Three Flashes or Below Threshold", "principle": "Operable",
        "guideline": "2.3 Seizures and Physical Reactions", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Web pages do not contain anything that flashes more than three times in any one second period.",
        "recommended_correction": "Eliminate rapid flashing effects in video, GIFs, or CSS animations.",
    },
    {
        "wcag_id": "2.4.1", "name": "Bypass Blocks", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "A mechanism is available to bypass blocks of content that are repeated on multiple web pages.",
        "recommended_correction": "Add a skip-to-main link (<a href='#main'>Skip to content</a>) and wrap primary content in <main>.",
    },
    {
        "wcag_id": "2.4.2", "name": "Page Titled", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "Web pages have titles that describe topic or purpose.",
        "recommended_correction": "Add a clear, unique <title> element inside <head> describing the page topic or purpose.",
    },
    {
        "wcag_id": "2.4.3", "name": "Focus Order", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Focusable components receive focus in an order that preserves meaning and operability.",
        "recommended_correction": "Remove positive tabindex (> 0) values and maintain logical DOM tab sequence.",
    },
    {
        "wcag_id": "2.4.4", "name": "Link Purpose (In Context)", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "The purpose of each link can be determined from the link text alone or its programmatic context.",
        "recommended_correction": "Replace empty or vague link labels ('click here', 'read more') with descriptive link text.",
    },
    {
        "wcag_id": "2.4.5", "name": "Multiple Ways", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "More than one way is available to locate a web page within a set of web pages.",
        "recommended_correction": "Provide site-wide navigation menus alongside site search, breadcrumbs, or a sitemap.",
    },
    {
        "wcag_id": "2.4.6", "name": "Headings and Labels", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "AA", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Headings and labels describe topic or purpose.",
        "recommended_correction": "Ensure every heading and form label is non-empty and clearly describes its section or input.",
    },
    {
        "wcag_id": "2.4.7", "name": "Focus Visible", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "AA", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Any keyboard operable user interface has a mode of operation where the keyboard focus indicator is visible.",
        "recommended_correction": "Never set outline: none on :focus without providing a clear visible replacement focus style.",
    },
    {
        "wcag_id": "2.4.11", "name": "Focus Not Obscured (Minimum)", "principle": "Operable",
        "guideline": "2.4 Navigable", "level": "AA", "is_wcag_22_new": True,
        "automation": "MANUAL_ONLY",
        "description": "When a UI component receives keyboard focus, it is not entirely hidden by author-created content.",
        "recommended_correction": "Apply scroll-margin-top / z-index spacing so sticky headers or cookie banners do not cover focused elements.",
    },
    {
        "wcag_id": "2.5.1", "name": "Pointer Gestures", "principle": "Operable",
        "guideline": "2.5 Input Modalities", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Functionality using multipoint or path-based gestures can be operated with a single pointer without path gestures.",
        "recommended_correction": "Offer standard tap/click controls alongside swipe or pinch gestures.",
    },
    {
        "wcag_id": "2.5.2", "name": "Pointer Cancellation", "principle": "Operable",
        "guideline": "2.5 Input Modalities", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "For single-pointer functionality, activation does not occur solely on the down-event without abort/undo.",
        "recommended_correction": "Trigger actions on click/pointerup rather than onmousedown or ontouchstart.",
    },
    {
        "wcag_id": "2.5.3", "name": "Label in Name", "principle": "Operable",
        "guideline": "2.5 Input Modalities", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "For components with visible text labels, the accessible name contains the visible text.",
        "recommended_correction": "Ensure aria-label includes the exact visible button or link label text.",
    },
    {
        "wcag_id": "2.5.4", "name": "Motion Actuation", "principle": "Operable",
        "guideline": "2.5 Input Modalities", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Functionality operated by device or user motion can also be operated via UI components and disabled.",
        "recommended_correction": "Provide button alternatives for shake/tilt actions and a setting to disable motion triggers.",
    },
    {
        "wcag_id": "2.5.7", "name": "Dragging Movements", "principle": "Operable",
        "guideline": "2.5 Input Modalities", "level": "AA", "is_wcag_22_new": True,
        "automation": "MANUAL_ONLY",
        "description": "Functionality that uses a dragging movement for operation can also be achieved by a single pointer without dragging.",
        "recommended_correction": "Provide click/tap buttons (e.g., move up/down, increment/decrement) alongside drag-and-drop or sliders.",
    },
    {
        "wcag_id": "2.5.8", "name": "Target Size (Minimum)", "principle": "Operable",
        "guideline": "2.5 Input Modalities", "level": "AA", "is_wcag_22_new": True,
        "automation": "HYBRID",
        "description": "Pointer input targets are at least 24 by 24 CSS pixels unless an exception or spacing condition applies.",
        "recommended_correction": "Ensure buttons, icon controls, and interactive targets have minimum 24x24 CSS pixel hit area or adequate spacing.",
    },

    # --- PRINCIPLE 3: UNDERSTANDABLE (13) ---
    {
        "wcag_id": "3.1.1", "name": "Language of Page", "principle": "Understandable",
        "guideline": "3.1 Readable", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "The default human language of each web page can be programmatically determined.",
        "recommended_correction": "Declare a valid BCP-47 language code on <html>, such as <html lang='en'>.",
    },
    {
        "wcag_id": "3.1.2", "name": "Language of Parts", "principle": "Understandable",
        "guideline": "3.1 Readable", "level": "AA", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "The human language of each passage or phrase that differs from the page language can be programmatically determined.",
        "recommended_correction": "Add valid lang attributes on passages in a different language (e.g., <span lang='fr'>).",
    },
    {
        "wcag_id": "3.2.1", "name": "On Focus", "principle": "Understandable",
        "guideline": "3.2 Predictable", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "When any component receives focus, it does not initiate an unexpected change of context.",
        "recommended_correction": "Remove navigation or form-submission triggers from focus events.",
    },
    {
        "wcag_id": "3.2.2", "name": "On Input", "principle": "Understandable",
        "guideline": "3.2 Predictable", "level": "A", "is_wcag_22_new": False,
        "automation": "HYBRID",
        "description": "Changing the setting of a UI component does not automatically cause a change of context unless advised beforehand.",
        "recommended_correction": "Provide an explicit submit/go button instead of auto-navigating inside onchange handlers.",
    },
    {
        "wcag_id": "3.2.3", "name": "Consistent Navigation", "principle": "Understandable",
        "guideline": "3.2 Predictable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Navigational mechanisms repeated across multiple pages occur in the same relative order.",
        "recommended_correction": "Keep primary header/sidebar navigation links in consistent relative order across pages.",
    },
    {
        "wcag_id": "3.2.4", "name": "Consistent Identification", "principle": "Understandable",
        "guideline": "3.2 Predictable", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Components that have the same functionality within a set of pages are identified consistently.",
        "recommended_correction": "Use identical labels, icons, and accessible names for recurring controls (e.g., Search, Login).",
    },
    {
        "wcag_id": "3.2.6", "name": "Consistent Help", "principle": "Understandable",
        "guideline": "3.2 Predictable", "level": "A", "is_wcag_22_new": True,
        "automation": "MANUAL_ONLY",
        "description": "Repeated help mechanisms across pages appear in the same relative order to other page content.",
        "recommended_correction": "Place Contact, Help, or Chat links in the same relative position across all site pages.",
    },
    {
        "wcag_id": "3.3.1", "name": "Error Identification", "principle": "Understandable",
        "guideline": "3.3 Input Assistance", "level": "A", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "If an input error is automatically detected, the item in error is identified and described to the user in text.",
        "recommended_correction": "Display clear inline error text and associate it with aria-invalid='true' and aria-describedby.",
    },
    {
        "wcag_id": "3.3.2", "name": "Labels or Instructions", "principle": "Understandable",
        "guideline": "3.3 Input Assistance", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "Labels or instructions are provided when content requires user input.",
        "recommended_correction": "Associate visible <label for='...'> or ARIA labels with every input, select, and textarea.",
    },
    {
        "wcag_id": "3.3.3", "name": "Error Suggestion", "principle": "Understandable",
        "guideline": "3.3 Input Assistance", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "If an input error is detected and suggestions for correction are known, provide them to the user.",
        "recommended_correction": "Include actionable format examples and fix hints inside validation error messages.",
    },
    {
        "wcag_id": "3.3.4", "name": "Error Prevention (Legal, Financial, Data)", "principle": "Understandable",
        "guideline": "3.3 Input Assistance", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Submissions causing legal commitments or financial/data changes are reversible, checked, or confirmed.",
        "recommended_correction": "Add confirmation summaries, edit-before-submit steps, or undo options on critical forms.",
    },
    {
        "wcag_id": "3.3.7", "name": "Redundant Entry", "principle": "Understandable",
        "guideline": "3.3 Input Assistance", "level": "A", "is_wcag_22_new": True,
        "automation": "MANUAL_ONLY",
        "description": "Information previously entered in the same process is auto-populated or available for selection.",
        "recommended_correction": "Pre-fill or allow selecting previously supplied form details across multi-step workflows.",
    },
    {
        "wcag_id": "3.3.8", "name": "Accessible Authentication (Minimum)", "principle": "Understandable",
        "guideline": "3.3 Input Assistance", "level": "AA", "is_wcag_22_new": True,
        "automation": "HYBRID",
        "description": "A cognitive function test is not required for authentication unless an alternative, assistance mechanism, or exemption is provided.",
        "recommended_correction": "Allow password-manager paste/autofill, passkeys, or non-cognitive login alternatives without CAPTCHA barriers.",
    },

    # --- PRINCIPLE 4: ROBUST (2) ---
    {
        "wcag_id": "4.1.2", "name": "Name, Role, Value", "principle": "Robust",
        "guideline": "4.1 Compatible", "level": "A", "is_wcag_22_new": False,
        "automation": "AUTOMATED",
        "description": "For all UI components, the name and role can be programmatically determined and states/values exposed.",
        "recommended_correction": "Give all buttons, links, inputs, custom ARIA controls, and iframes valid accessible names/titles and unique IDs.",
    },
    {
        "wcag_id": "4.1.3", "name": "Status Messages", "principle": "Robust",
        "guideline": "4.1 Compatible", "level": "AA", "is_wcag_22_new": False,
        "automation": "MANUAL_ONLY",
        "description": "Status messages can be programmatically determined through role or properties without receiving focus.",
        "recommended_correction": "Announce dynamic toast, loading, or validation updates using role='status', role='alert', or aria-live.",
    },
]

_CATALOG_BY_ID = {entry["wcag_id"]: entry for entry in WCAG_22_CATALOGUE}
_BCP47_RE = re.compile(r"^[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_GENERIC_LINK_TEXTS = {"click here", "read more", "more", "here", "link", "learn more"}


def get_wcag_rule(wcag_id):
    """Return metadata dictionary for a WCAG 2.2 criterion ID if present."""

    return _CATALOG_BY_ID.get(wcag_id, {})


def _norm_text(value):
    return " ".join(str(value or "").strip().lower().split())


def _parse_rgb_tuple(color):
    if not color or not isinstance(color, str) or not color.startswith("rgb"):
        return None
    try:
        inside = color[color.find("(") + 1:color.find(")")]
        rgb = tuple(int(float(part.strip())) for part in inside.split(",")[:3])
        return rgb if len(rgb) == 3 else None
    except (ValueError, TypeError):
        return None


def _snippet(tag, max_len=160):
    if tag is None:
        return ""
    raw = " ".join(str(tag).split())
    return raw[:max_len] + ("..." if len(raw) > max_len else "")


def _collect_dom_signals(crawl_data):
    """Collect deterministic DOM/CSS/contrast telemetry from crawl_data without modifying crawler.py."""

    data = crawl_data or {}
    html = data.get("html") or ""
    soup = BeautifulSoup(html, "html.parser")
    style_text = "\n".join(tag.get_text(" ", strip=True) for tag in soup.find_all("style"))

    # 1. Headings & skips
    heading_tags = soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"])
    headings = [
        {"tag": h.name.lower(), "level": int(h.name[1]), "text": h.get_text(" ", strip=True), "el": h}
        for h in heading_tags
    ]
    empty_headings = [h for h in headings if not h["text"]]
    h1_valid = any(h["tag"] == "h1" and h["text"] for h in headings)
    heading_skips = []
    for idx in range(1, len(headings)):
        prev_lvl = headings[idx - 1]["level"]
        curr_lvl = headings[idx]["level"]
        if curr_lvl - prev_lvl > 1:
            heading_skips.append(
                (f"h{prev_lvl} -> h{curr_lvl}", _snippet(headings[idx]["el"]))
            )

    # 2. Images & non-text controls
    imgs = soup.find_all("img")
    missing_alt_imgs = [img for img in imgs if not img.has_attr("alt")]
    empty_alt_imgs = [img for img in imgs if img.has_attr("alt") and (img.get("alt") or "") == ""]
    img_inputs = [
        inp for inp in soup.find_all("input")
        if (inp.get("type") or "").lower() == "image"
        and not (inp.get("alt") or inp.get("aria-label") or inp.get("aria-labelledby") or "").strip()
    ]
    areas_missing_alt = [
        area for area in soup.find_all("area")
        if area.has_attr("href") and not (area.get("alt") or area.get("aria-label") or "").strip()
    ]

    # 3. Tables missing headers
    tables = soup.find_all("table")
    tables_missing_th = [
        tbl for tbl in tables
        if tbl.find("td") is not None and tbl.find("th") is None and (tbl.get("role") or "").lower() not in ("presentation", "none")
    ]

    # 4. Forms & labels (including standalone inputs)
    labels = soup.find_all("label")
    label_for_ids = {lbl.get("for") for lbl in labels if lbl.get("for") and lbl.get_text(" ", strip=True)}
    empty_labels = [lbl for lbl in labels if not lbl.get_text(" ", strip=True)]
    all_fields = soup.find_all(["input", "textarea", "select"])
    interactive_fields = [
        f for f in all_fields
        if (f.get("type") or "").lower() not in ("hidden", "submit", "button", "reset", "image")
    ]
    unlabelled_fields = []
    for fld in interactive_fields:
        fid = fld.get("id")
        has_for_lbl = bool(fid and fid in label_for_ids)
        wrapping_lbl = fld.find_parent("label")
        has_wrap_lbl = bool(wrapping_lbl and wrapping_lbl.get_text(" ", strip=True))
        has_aria = bool((fld.get("aria-label") or "").strip() or (fld.get("aria-labelledby") or "").strip())
        if not (has_for_lbl or has_wrap_lbl or has_aria):
            unlabelled_fields.append(fld)

    # 5. Autocomplete personal inputs (1.3.5)
    personal_tokens = ("email", "tel", "phone", "name", "fname", "lname", "address", "zip", "postal", "username")
    personal_inputs_missing_ac = []
    personal_inputs_total = 0
    for fld in soup.find_all("input"):
        itype = (fld.get("type") or "text").lower()
        name_id = f"{fld.get('name') or ''} {fld.get('id') or ''}".lower()
        if itype in ("email", "tel") or any(tok in name_id for tok in personal_tokens):
            personal_inputs_total += 1
            ac = (fld.get("autocomplete") or "").strip().lower()
            if not ac or ac == "off":
                personal_inputs_missing_ac.append(fld)

    # 6. Buttons & links
    buttons = soup.find_all("button")
    unnamed_buttons = []
    label_in_name_mismatches = []
    for btn in buttons:
        copy = BeautifulSoup(str(btn), "html.parser").button
        for hid in copy.select('[aria-hidden="true"]'):
            hid.decompose()
        vis = copy.get_text(" ", strip=True)
        al = (btn.get("aria-label") or "").strip()
        alb = (btn.get("aria-labelledby") or "").strip()
        if not (vis or al or alb):
            unnamed_buttons.append(btn)
        if vis and al and _norm_text(vis) not in _norm_text(al):
            label_in_name_mismatches.append((btn, vis, al))

    links = soup.find_all("a")
    empty_links = []
    vague_links = []
    has_skip_link = False
    for idx, lnk in enumerate(links):
        vis = lnk.get_text(" ", strip=True)
        al = (lnk.get("aria-label") or "").strip()
        alb = (lnk.get("aria-labelledby") or "").strip()
        href = (lnk.get("href") or "").strip()
        if not (vis or al or alb):
            empty_links.append(lnk)
        else:
            if vis and _norm_text(vis) in _GENERIC_LINK_TEXTS and not al:
                vague_links.append(lnk)
            if vis and al and _norm_text(vis) not in _norm_text(al):
                label_in_name_mismatches.append((lnk, vis, al))
        if idx < 5 and href.startswith("#") and len(href) > 1 and (vis or al):
            has_skip_link = True

    # 7. Iframes, duplicate IDs, custom ARIA roles
    iframes_missing_title = [
        ifr for ifr in soup.find_all("iframe")
        if not (ifr.get("title") or ifr.get("aria-label") or "").strip()
        and (ifr.get("aria-hidden") or "").lower() != "true"
    ]
    seen_ids = {}
    duplicate_ids = []
    for el in soup.find_all(id=True):
        el_id = str(el.get("id") or "").strip()
        if not el_id:
            continue
        if el_id in seen_ids:
            duplicate_ids.append((el_id, el))
        else:
            seen_ids[el_id] = el

    custom_aria_unnamed = []
    for role_el in soup.select('[role="button"], [role="link"], [role="checkbox"], [role="textbox"]'):
        vis = role_el.get_text(" ", strip=True)
        al = (role_el.get("aria-label") or "").strip()
        alb = (role_el.get("aria-labelledby") or "").strip()
        if not (vis or al or alb):
            custom_aria_unnamed.append(role_el)

    # 8. Landmarks (2.4.1)
    has_main_landmark = bool(soup.find("main") or soup.select('[role="main"]'))

    # 9. Viewport zoom lock (1.4.4 / 1.4.10)
    zoom_locked_meta = None
    for meta in soup.find_all("meta"):
        if (meta.get("name") or "").lower() == "viewport":
            content = (meta.get("content") or "").lower()
            if "user-scalable=no" in content or "user-scalable=0" in content or re.search(r"maximum-scale\s*=\s*1(\.0+)?(?:\s|,|$)", content):
                zoom_locked_meta = meta
                break

    # 10. Tabindex, onclick on non-interactive, focus outline suppression, onchange/onfocus context change, pointer down
    positive_tabindex = []
    for el in soup.find_all(tabindex=True):
        try:
            if int(str(el.get("tabindex")).strip()) > 0:
                positive_tabindex.append(el)
        except ValueError:
            pass

    clickable_non_interactive = [
        el for el in soup.find_all(["div", "span", "p", "img", "li", "td"])
        if el.has_attr("onclick")
        and not (el.has_attr("tabindex") and (el.has_attr("onkeydown") or el.has_attr("onkeyup") or el.has_attr("onkeypress")))
    ]

    focus_outline_hidden = bool(
        re.search(r":focus\b[^}]*outline\s*:\s*(none|0)\b", style_text, re.IGNORECASE)
        and not re.search(r":focus\b[^}]*(box-shadow|border\s*:)", style_text, re.IGNORECASE)
    ) or any(
        "outline:none" in (el.get("style") or "").replace(" ", "").lower()
        or "outline:0" in (el.get("style") or "").replace(" ", "").lower()
        for el in soup.find_all(style=True)
    )

    onfocus_context_els = [
        el for el in soup.find_all(onfocus=True)
        if any(tok in (el.get("onfocus") or "").lower() for tok in ("submit(", "location", "window.open"))
    ]
    onchange_context_els = [
        el for el in soup.find_all(onchange=True)
        if any(tok in (el.get("onchange") or "").lower() for tok in ("submit(", "location", "window.open"))
    ]
    mousedown_only_els = [
        el for el in soup.find_all(["button", "a"])
        if (el.has_attr("onmousedown") or el.has_attr("ontouchstart")) and not el.has_attr("onclick")
    ]

    # 11. Meta refresh, marquee/blink, media/autoplay/captions
    meta_refresh = [
        meta for meta in soup.find_all("meta")
        if (meta.get("http-equiv") or "").lower() == "refresh"
        and re.match(r"^\s*[1-9]\d*", (meta.get("content") or ""))
    ]
    motion_bad = soup.find_all(["marquee", "blink"])
    videos = soup.find_all("video")
    videos_without_captions = [
        v for v in videos
        if not v.find("track", attrs={"kind": re.compile(r"^(captions|subtitles)$", re.I)})
    ]
    autoplay_unmuted = [
        m for m in soup.find_all(["audio", "video"])
        if m.has_attr("autoplay") and not m.has_attr("muted") and not m.has_attr("controls")
    ]

    # 12. Contrast data
    low_contrast_items = []
    contrast_checked = 0
    for item in data.get("color_data", []):
        if not (item.get("text") or "").strip():
            continue
        fg = _parse_rgb_tuple(item.get("color"))
        bg = _parse_rgb_tuple(item.get("background_color"))
        if fg is None or bg is None or fg == bg:
            continue
        contrast_checked += 1
        res = check_contrast(fg, bg)
        if res["contrast_ratio"] < 4.5:
            low_contrast_items.append((item.get("tag", "element"), res["contrast_ratio"]))

    # 13. Inline [lang] validation (3.1.2)
    invalid_inline_lang = [
        el for el in soup.find_all(lang=True)
        if el.name != "html" and not _BCP47_RE.match(str(el.get("lang") or "").strip())
    ]

    # 14. Target size hints (2.5.8)
    undersized_targets = []
    for el in buttons + links:
        st = (el.get("style") or "").replace(" ", "").lower()
        mw = re.search(r"(?:^|;)width:(\d+)px", st)
        mh = re.search(r"(?:^|;)height:(\d+)px", st)
        if (mw and int(mw.group(1)) < 24) or (mh and int(mh.group(1)) < 24):
            undersized_targets.append(el)

    # 15. Authentication & CAPTCHA signals (3.3.8)
    password_inputs = [
        fld for fld in soup.find_all("input")
        if (fld.get("type") or "").lower() == "password"
    ]
    blocked_pw_inputs = [
        pw for pw in password_inputs
        if "return false" in (pw.get("onpaste") or "").lower()
        or "preventdefault" in (pw.get("onpaste") or "").lower()
        or (pw.get("autocomplete") or "").strip().lower() == "off"
    ]
    has_captcha = bool(re.search(r"recaptcha|hcaptcha|turnstile|g-recaptcha|captcha", html, re.I))

    # 16. Help links (3.2.6), status live regions (4.1.3), sticky header CSS (2.4.11), orientation CSS (1.3.4)
    help_links = [
        lnk for lnk in links
        if any(tok in f"{lnk.get_text(' ', strip=True)} {lnk.get('href') or ''}".lower() for tok in ("help", "support", "contact", "mailto:", "tel:"))
    ]
    live_regions = soup.select('[aria-live], [role="status"], [role="alert"]')
    has_fixed_sticky = bool(re.search(r"position\s*:\s*(fixed|sticky)", style_text, re.I))
    has_orientation_lock = bool(re.search(r"@media[^\{]*orientation\s*:\s*(portrait|landscape)[^\{]*\{[^}]*display\s*:\s*none", style_text, re.I | re.S))

    return {
        "soup": soup,
        "page_url": data.get("url") or "",
        "title": data.get("title") or "",
        "language": data.get("language"),
        "headings": headings,
        "empty_headings": empty_headings,
        "h1_valid": h1_valid,
        "heading_skips": heading_skips,
        "heading_warnings": data.get("heading_warnings", []),
        "imgs": imgs,
        "missing_alt_imgs": missing_alt_imgs,
        "empty_alt_imgs": empty_alt_imgs,
        "img_inputs": img_inputs,
        "areas_missing_alt": areas_missing_alt,
        "tables_missing_th": tables_missing_th,
        "unlabelled_fields": unlabelled_fields,
        "empty_labels": empty_labels,
        "interactive_fields": interactive_fields,
        "personal_inputs_total": personal_inputs_total,
        "personal_inputs_missing_ac": personal_inputs_missing_ac,
        "buttons": buttons,
        "unnamed_buttons": unnamed_buttons,
        "links": links,
        "empty_links": empty_links,
        "vague_links": vague_links,
        "has_skip_link": has_skip_link,
        "has_main_landmark": has_main_landmark,
        "label_in_name_mismatches": label_in_name_mismatches,
        "iframes_missing_title": iframes_missing_title,
        "duplicate_ids": duplicate_ids,
        "custom_aria_unnamed": custom_aria_unnamed,
        "zoom_locked_meta": zoom_locked_meta,
        "positive_tabindex": positive_tabindex,
        "clickable_non_interactive": clickable_non_interactive,
        "focus_outline_hidden": focus_outline_hidden,
        "onfocus_context_els": onfocus_context_els,
        "onchange_context_els": onchange_context_els,
        "mousedown_only_els": mousedown_only_els,
        "meta_refresh": meta_refresh,
        "motion_bad": motion_bad,
        "videos": videos,
        "videos_without_captions": videos_without_captions,
        "autoplay_unmuted": autoplay_unmuted,
        "contrast_checked": contrast_checked,
        "low_contrast_items": low_contrast_items,
        "invalid_inline_lang": invalid_inline_lang,
        "undersized_targets": undersized_targets,
        "password_inputs": password_inputs,
        "blocked_pw_inputs": blocked_pw_inputs,
        "has_captcha": has_captcha,
        "help_links": help_links,
        "live_regions": live_regions,
        "has_fixed_sticky": has_fixed_sticky,
        "has_orientation_lock": has_orientation_lock,
        "draggable_els": soup.select('[draggable="true"]'),
    }


def _evaluate_single_criterion(rule, sig):
    """Evaluate one WCAG 2.2 catalogue criterion into exact rule result metadata."""

    wid = rule["wcag_id"]
    status = "MANUAL_REVIEW"
    tested_automatically = False
    evidence = "Requires human judgment, keyboard walkthrough, or assistive technology testing."
    affected_element = ""
    method = "Manual Review Required (Not Verifiable Automatically)"

    if wid == "1.1.1":
        method = "Automated DOM Inspection + Manual Decorative Image Check"
        tested_automatically = True
        if sig["missing_alt_imgs"]:
            status = "FAIL"
            evidence = f"{len(sig['missing_alt_imgs'])} <img> element(s) missing the alt attribute."
            affected_element = _snippet(sig["missing_alt_imgs"][0])
        elif sig["img_inputs"]:
            status = "FAIL"
            evidence = f"{len(sig['img_inputs'])} image <input type='image'> control(s) missing alt text."
            affected_element = _snippet(sig["img_inputs"][0])
        elif sig["areas_missing_alt"]:
            status = "FAIL"
            evidence = f"{len(sig['areas_missing_alt'])} image-map <area> element(s) missing alt text."
            affected_element = _snippet(sig["areas_missing_alt"][0])
        elif sig["empty_alt_imgs"]:
            status = "MANUAL_REVIEW"
            evidence = f"{len(sig['empty_alt_imgs'])} <img> element(s) have empty alt=''; confirm images are purely decorative."
            affected_element = _snippet(sig["empty_alt_imgs"][0])
        else:
            status = "PASS"
            evidence = f"Checked {len(sig['imgs'])} image(s); all have non-empty alt attributes."

    elif wid == "1.2.2":
        method = "Automated <video>/<track> Check + Manual Caption Review"
        if sig["videos_without_captions"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['videos_without_captions'])} <video> element(s) lack a <track kind='captions'> element."
            affected_element = _snippet(sig["videos_without_captions"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = (
                f"{len(sig['videos'])} <video> element(s) with tracks detected; human review needed for caption accuracy."
                if sig["videos"]
                else "No <video> elements detected; verify any embedded media players provide synchronized captions."
            )

    elif wid == "1.3.1":
        method = "Automated Semantic Structure & Relationship Check"
        tested_automatically = True
        issues_131 = []
        first_el = ""
        if not sig["h1_valid"]:
            issues_131.append("missing non-empty <h1> heading")
        if sig["heading_skips"]:
            issues_131.append(f"heading level skip ({sig['heading_skips'][0][0]})")
            first_el = first_el or sig["heading_skips"][0][1]
        if sig["tables_missing_th"]:
            issues_131.append(f"{len(sig['tables_missing_th'])} data <table> lacking <th> headers")
            first_el = first_el or _snippet(sig["tables_missing_th"][0])
        if sig["unlabelled_fields"]:
            issues_131.append(f"{len(sig['unlabelled_fields'])} form control(s) lacking programmatic label")
            first_el = first_el or _snippet(sig["unlabelled_fields"][0])

        if issues_131:
            status = "FAIL"
            evidence = "Semantic relationship issues: " + "; ".join(issues_131) + "."
            affected_element = first_el
        elif sig["heading_warnings"]:
            status = "MANUAL_REVIEW"
            evidence = f"{len(sig['heading_warnings'])} styled element(s) resemble headings without semantic <h1>-<h6> tags."
        else:
            status = "PASS"
            evidence = "Non-empty <h1>, valid heading order, table headers, and form label bindings verified."

    elif wid == "1.3.2":
        method = "Automated Positive Tabindex Check + Manual Sequence Review"
        if sig["positive_tabindex"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['positive_tabindex'])} element(s) use tabindex > 0, which disrupts DOM reading/tab sequence."
            affected_element = _snippet(sig["positive_tabindex"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No positive tabindex values found; human inspection needed to confirm CSS visual order matches DOM sequence."

    elif wid == "1.3.4":
        method = "Automated Orientation CSS Check + Manual Rotation Test"
        if sig["has_orientation_lock"]:
            tested_automatically = True
            status = "FAIL"
            evidence = "Detected stylesheet rule hiding content based on viewport orientation."
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No static orientation lock rule detected; portrait and landscape rendering require visual verification."

    elif wid == "1.3.5":
        method = "Automated Form Input Autocomplete Attribute Inspection"
        tested_automatically = True
        if sig["personal_inputs_missing_ac"]:
            status = "FAIL"
            evidence = f"{len(sig['personal_inputs_missing_ac'])} personal-data input(s) missing valid autocomplete attribute."
            affected_element = _snippet(sig["personal_inputs_missing_ac"][0])
        else:
            status = "PASS"
            evidence = (
                f"All {sig['personal_inputs_total']} personal-data input(s) declare valid autocomplete values."
                if sig["personal_inputs_total"] > 0
                else "No personal-data input fields detected requiring autocomplete tokens."
            )

    elif wid == "1.4.2":
        method = "Automated Audio/Video Autoplay Check"
        if sig["autoplay_unmuted"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['autoplay_unmuted'])} media element(s) set autoplay without muted or controls."
            affected_element = _snippet(sig["autoplay_unmuted"][0])
        else:
            tested_automatically = True
            status = "PASS"
            evidence = "No unmuted autoplay audio/video elements without controls were detected."

    elif wid == "1.4.3":
        method = "Automated Computed Color Contrast Check (WCAG AA >= 4.5:1)"
        if sig["low_contrast_items"]:
            tested_automatically = True
            status = "FAIL"
            worst_tag, worst_ratio = min(sig["low_contrast_items"], key=lambda p: p[1])
            evidence = f"{len(sig['low_contrast_items'])} text element(s) below 4.5:1 contrast (lowest: {worst_ratio}:1 on <{worst_tag}>)."
            affected_element = f"<{worst_tag}>"
        elif sig["contrast_checked"] > 0:
            tested_automatically = True
            status = "PASS"
            evidence = f"All {sig['contrast_checked']} computed text/background color pair(s) meet >= 4.5:1 ratio."
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No computed foreground/background color pairs captured; run a live URL crawl or manual contrast inspection."

    elif wid == "1.4.4":
        method = "Automated Viewport Meta Zoom Check + Manual 200% Zoom Test"
        if sig["zoom_locked_meta"] is not None:
            tested_automatically = True
            status = "FAIL"
            evidence = "Viewport meta tag disables pinch/browser zooming (user-scalable=no or maximum-scale=1)."
            affected_element = _snippet(sig["zoom_locked_meta"])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "Viewport meta does not block zoom; manual 200% browser text-resize verification is required."

    elif wid == "1.4.10":
        method = "Automated Viewport Check + Manual 320px Reflow Inspection"
        if sig["zoom_locked_meta"] is not None:
            tested_automatically = True
            status = "FAIL"
            evidence = "Viewport zoom restriction interferes with accessible reflow and magnification."
            affected_element = _snippet(sig["zoom_locked_meta"])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "Manual inspection at 320 CSS px viewport width is required to verify zero horizontal overflow."

    elif wid == "2.1.1":
        method = "Automated Click-Handler Keyboard Check + Manual Keyboard Walk"
        if sig["clickable_non_interactive"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['clickable_non_interactive'])} non-interactive element(s) have onclick without keyboard/focusable support."
            affected_element = _snippet(sig["clickable_non_interactive"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No static non-interactive onclick barriers detected; full keyboard navigation requires manual Tab/Enter/Space testing."

    elif wid == "2.2.1":
        method = "Automated Meta Refresh Check + Manual Session Timeout Review"
        if sig["meta_refresh"]:
            tested_automatically = True
            status = "FAIL"
            evidence = "Detected <meta http-equiv='refresh'> timed page redirect without adjustable user control."
            affected_element = _snippet(sig["meta_refresh"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No <meta http-equiv='refresh'> detected; inspect JavaScript or server session timeouts manually."

    elif wid == "2.2.2":
        method = "Automated Motion Element Check + Manual Animation Review"
        if sig["motion_bad"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"Detected deprecated auto-moving <{sig['motion_bad'][0].name}> element without pause/stop controls."
            affected_element = _snippet(sig["motion_bad"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No <marquee>/<blink> elements found; manually inspect carousels or auto-updating widgets for pause controls."

    elif wid == "2.4.1":
        method = "Automated Skip-Link & Main Landmark Inspection"
        tested_automatically = True
        if sig["has_skip_link"] or sig["has_main_landmark"]:
            status = "PASS"
            parts = []
            if sig["has_skip_link"]:
                parts.append("in-page skip link")
            if sig["has_main_landmark"]:
                parts.append("<main> landmark")
            evidence = "Bypass mechanism detected: " + " and ".join(parts) + "."
        else:
            status = "FAIL"
            evidence = "Neither an in-page skip link (<a href='#...'>) nor a <main> / [role='main'] landmark was detected."

    elif wid == "2.4.2":
        method = "Automated Document Title Inspection"
        tested_automatically = True
        if sig["title"].strip():
            status = "PASS"
            evidence = f"Document declares page title: '{sig['title'].strip()[:80]}'."
        else:
            status = "FAIL"
            evidence = "Document is missing a non-empty <title> element."
            affected_element = "<head> (missing <title>)"

    elif wid == "2.4.3":
        method = "Automated Positive Tabindex Check + Manual Focus Order Walk"
        if sig["positive_tabindex"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['positive_tabindex'])} element(s) set positive tabindex (> 0), altering natural focus sequence."
            affected_element = _snippet(sig["positive_tabindex"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No positive tabindex values found; human keyboard walkthrough needed to verify logical focus order."

    elif wid == "2.4.4":
        method = "Automated Link Accessible Name & Ambiguity Inspection"
        tested_automatically = True
        if sig["empty_links"]:
            status = "FAIL"
            evidence = f"{len(sig['empty_links'])} anchor link(s) lack visible text or an ARIA accessible name."
            affected_element = _snippet(sig["empty_links"][0])
        elif sig["vague_links"]:
            status = "FAIL"
            evidence = f"{len(sig['vague_links'])} link(s) use generic non-descriptive text such as '{sig['vague_links'][0].get_text(' ', strip=True)}'."
            affected_element = _snippet(sig["vague_links"][0])
        else:
            status = "PASS"
            evidence = f"Inspected {len(sig['links'])} link(s); all provide descriptive accessible text or ARIA labels."

    elif wid == "2.4.6":
        method = "Automated Heading/Label Presence + Manual Clarity Review"
        if sig["empty_headings"] or sig["empty_labels"] or sig["unlabelled_fields"]:
            tested_automatically = True
            status = "FAIL"
            if sig["empty_headings"]:
                evidence = f"{len(sig['empty_headings'])} empty heading element(s) detected."
                affected_element = _snippet(sig["empty_headings"][0]["el"])
            elif sig["empty_labels"]:
                evidence = f"{len(sig['empty_labels'])} empty <label> element(s) detected."
                affected_element = _snippet(sig["empty_labels"][0])
            else:
                evidence = f"{len(sig['unlabelled_fields'])} form input(s) lack descriptive labels."
                affected_element = _snippet(sig["unlabelled_fields"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "Headings and form labels are non-empty; human review required to verify descriptions are meaningful."

    elif wid == "2.4.7":
        method = "Automated CSS Focus-Outline Check + Manual Tab Verification"
        if sig["focus_outline_hidden"]:
            tested_automatically = True
            status = "FAIL"
            evidence = "Stylesheet or inline CSS suppresses :focus outline (outline: none/0) without visible replacement styling."
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No static focus outline suppression detected; press Tab across all controls to confirm focus visibility."

    elif wid == "2.4.11":
        method = "Automated Sticky/Fixed CSS Pre-Check + Manual Scroll/Focus Inspection"
        tested_automatically = False
        status = "MANUAL_REVIEW"
        evidence = (
            "Sticky or fixed positioning CSS rules detected; manual Tab testing needed to confirm focused items are not fully hidden."
            if sig["has_fixed_sticky"]
            else "Manual keyboard Tab and scroll testing required to confirm author overlays do not obscure focused controls."
        )

    elif wid == "2.5.2":
        method = "Automated Down-Event Check + Manual Pointer Release Verification"
        if sig["mousedown_only_els"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['mousedown_only_els'])} control(s) bind mousedown/touchstart without click cancellation."
            affected_element = _snippet(sig["mousedown_only_els"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No static down-event handlers found on buttons/links; verify pointer up-event behavior manually."

    elif wid == "2.5.3":
        method = "Automated Visible Label vs ARIA Name Matching"
        tested_automatically = True
        if sig["label_in_name_mismatches"]:
            el, vis, al = sig["label_in_name_mismatches"][0]
            status = "FAIL"
            evidence = f"{len(sig['label_in_name_mismatches'])} control(s) have aria-label ('{al}') omitting visible text ('{vis}')."
            affected_element = _snippet(el)
        else:
            status = "PASS"
            evidence = "Checked interactive controls; no aria-label overrides conflict with visible button/link labels."

    elif wid == "2.5.7":
        method = "Automated Draggable Attribute Detection + Manual Gesture Review"
        tested_automatically = False
        status = "MANUAL_REVIEW"
        if sig["draggable_els"]:
            evidence = f"{len(sig['draggable_els'])} [draggable='true'] element(s) detected; verify single-pointer non-drag alternatives."
            affected_element = _snippet(sig["draggable_els"][0])
        else:
            evidence = "Requires human inspection to confirm any drag/slider interactions also work via single-pointer clicks."

    elif wid == "2.5.8":
        method = "Automated Inline Size Check + Manual 24x24 CSS px Inspection"
        if sig["undersized_targets"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['undersized_targets'])} target(s) declare inline width/height smaller than 24x24 CSS px."
            affected_element = _snippet(sig["undersized_targets"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No undersized inline target styles detected; verify rendered target bounding boxes (>= 24x24 CSS px) manually."

    elif wid == "3.1.1":
        method = "Automated HTML Document Language Attribute Check"
        tested_automatically = True
        lang = sig["language"]
        if isinstance(lang, str) and lang.strip() and _BCP47_RE.match(lang.strip()):
            status = "PASS"
            evidence = f"<html> declares valid primary language code '{lang.strip()}'."
        elif isinstance(lang, str) and lang.strip():
            status = "FAIL"
            evidence = f"<html> lang attribute '{lang.strip()}' is not a valid BCP-47 language tag."
            affected_element = f'<html lang="{lang.strip()}">'
        else:
            status = "FAIL"
            evidence = "<html> root element is missing the lang attribute."
            affected_element = "<html>"

    elif wid == "3.1.2":
        method = "Automated Inline [lang] Check + Manual Copy Review"
        if sig["invalid_inline_lang"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['invalid_inline_lang'])} element(s) inside <body> use a malformed lang attribute."
            affected_element = _snippet(sig["invalid_inline_lang"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "Any inline lang attributes checked valid; human reading needed to detect untagged foreign-language passages."

    elif wid == "3.2.1":
        method = "Automated onfocus Check + Manual Focus Stability Test"
        if sig["onfocus_context_els"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['onfocus_context_els'])} element(s) trigger navigation/submission on focus."
            affected_element = _snippet(sig["onfocus_context_els"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No static onfocus context changes found; manually verify focusing controls causes no unexpected transitions."

    elif wid == "3.2.2":
        method = "Automated onchange Context-Change Check + Manual Input Test"
        if sig["onchange_context_els"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['onchange_context_els'])} input/select element(s) trigger form submit or navigation directly on change."
            affected_element = _snippet(sig["onchange_context_els"][0])
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "No static onchange submit/navigation triggers detected; verify dynamic inputs manually."

    elif wid == "3.2.6":
        method = "Automated Help Link Detection + Manual Multi-Page Order Check"
        tested_automatically = False
        status = "MANUAL_REVIEW"
        evidence = (
            f"Detected {len(sig['help_links'])} help/contact link(s); verify consistent relative order across site pages."
            if sig["help_links"]
            else "No static help/contact links identified on this page; verify consistent help placement across site pages."
        )

    elif wid == "3.3.2":
        method = "Automated Form Control Label Association Inspection"
        tested_automatically = True
        if sig["unlabelled_fields"]:
            status = "FAIL"
            evidence = f"{len(sig['unlabelled_fields'])} input/select/textarea control(s) lack an associated <label> or ARIA label."
            affected_element = _snippet(sig["unlabelled_fields"][0])
        else:
            status = "PASS"
            evidence = (
                f"All {len(sig['interactive_fields'])} form input control(s) have associated <label> or ARIA naming."
                if sig["interactive_fields"]
                else "No unlabelled form input controls detected on this page."
            )

    elif wid == "3.3.8":
        method = "Automated Authentication & Anti-Paste/CAPTCHA Check"
        if sig["blocked_pw_inputs"]:
            tested_automatically = True
            status = "FAIL"
            evidence = f"{len(sig['blocked_pw_inputs'])} password input(s) disable paste or autocomplete='off', blocking password managers."
            affected_element = _snippet(sig["blocked_pw_inputs"][0])
        elif sig["has_captcha"]:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = "CAPTCHA markers detected in HTML; verify a non-cognitive or accessible authentication alternative is offered."
        else:
            tested_automatically = False
            status = "MANUAL_REVIEW"
            evidence = (
                f"{len(sig['password_inputs'])} password field(s) found without anti-paste blocks; verify complete login flow supports password managers/passkeys."
                if sig["password_inputs"]
                else "No password authentication form detected on this page; verify any external sign-in pages manually."
            )

    elif wid == "4.1.2":
        method = "Automated Name, Role, ARIA & Iframe Title Inspection"
        tested_automatically = True
        issues_412 = []
        first_el = ""
        if sig["unnamed_buttons"]:
            issues_412.append(f"{len(sig['unnamed_buttons'])} unnamed <button>")
            first_el = first_el or _snippet(sig["unnamed_buttons"][0])
        if sig["empty_links"]:
            issues_412.append(f"{len(sig['empty_links'])} empty <a> link")
            first_el = first_el or _snippet(sig["empty_links"][0])
        if sig["unlabelled_fields"]:
            issues_412.append(f"{len(sig['unlabelled_fields'])} unlabelled form input(s)")
            first_el = first_el or _snippet(sig["unlabelled_fields"][0])
        if sig["iframes_missing_title"]:
            issues_412.append(f"{len(sig['iframes_missing_title'])} <iframe> lacking title")
            first_el = first_el or _snippet(sig["iframes_missing_title"][0])
        if sig["custom_aria_unnamed"]:
            issues_412.append(f"{len(sig['custom_aria_unnamed'])} custom ARIA role widget(s) lacking accessible name")
            first_el = first_el or _snippet(sig["custom_aria_unnamed"][0])
        if sig["duplicate_ids"]:
            issues_412.append(f"{len(sig['duplicate_ids'])} duplicate id attribute(s)")
            first_el = first_el or _snippet(sig["duplicate_ids"][0][1])

        if issues_412:
            status = "FAIL"
            evidence = "Programmatic name/role/state barriers: " + "; ".join(issues_412) + "."
            affected_element = first_el
        else:
            status = "PASS"
            evidence = "Inspected buttons, links, form fields, iframes, custom roles, and IDs; all expose valid names/titles."

    elif wid == "4.1.3":
        method = "Automated Live-Region Detection + Manual Dynamic Announcement Test"
        tested_automatically = False
        status = "MANUAL_REVIEW"
        evidence = (
            f"Detected {len(sig['live_regions'])} ARIA live region(s); verify dynamic updates announce without focus shifts."
            if sig["live_regions"]
            else "No static ARIA live regions found; manually verify dynamic notifications/errors use status/alert roles."
        )

    else:
        # Pure MANUAL_ONLY criteria (cannot be verified automatically — never marked PASS)
        tested_automatically = False
        status = "MANUAL_REVIEW"

    # Determine honest mutually exclusive automation flag:
    # True when deterministic or hybrid DOM/CSS pre-check ran; False for MANUAL_ONLY (or 1.4.3 with 0 color pairs)
    if wid == "1.4.3":
        tested_automatically = sig["contrast_checked"] > 0 or bool(sig["low_contrast_items"])
    elif rule["automation"] in ("AUTOMATED", "HYBRID"):
        tested_automatically = True
    else:
        tested_automatically = False

    return {
        "wcag_id": rule["wcag_id"],
        "name": rule["name"],
        "principle": rule["principle"],
        "guideline": rule["guideline"],
        "level": rule["level"],
        "is_wcag_22_new": rule["is_wcag_22_new"],
        "description": rule["description"],
        "evaluation_method": method,
        "automated_coverage": (
            "Automated"
            if tested_automatically and rule["automation"] == "AUTOMATED"
            else ("Hybrid (Pre-checked + Manual Review)" if tested_automatically else "Not Evaluated Automatically")
        ),
        "tested_automatically": tested_automatically,
        "status": status,
        "evidence": evidence,
        "affected_element": affected_element,
        "page_url": sig["page_url"],
        "recommended_correction": rule["recommended_correction"],
    }


def evaluate_wcag_22(crawl_data):
    """Evaluate all 55 WCAG 2.2 Level A & AA criteria with mutually exclusive coverage counts."""

    sig = _collect_dom_signals(crawl_data)
    criteria_results = [_evaluate_single_criterion(rule, sig) for rule in WCAG_22_CATALOGUE]

    total = len(criteria_results)
    passed = sum(1 for c in criteria_results if c["status"] == "PASS")
    failed = sum(1 for c in criteria_results if c["status"] == "FAIL")
    # Mutually exclusive breakdown across all 55 criteria:
    # passed + failed + manual_review_checked + not_evaluated_criteria == 55
    manual_review_checked = sum(
        1 for c in criteria_results
        if c["status"] == "MANUAL_REVIEW" and c["tested_automatically"]
    )
    not_evaluated = sum(
        1 for c in criteria_results
        if c["status"] == "MANUAL_REVIEW" and not c["tested_automatically"]
    )
    manual = manual_review_checked + not_evaluated
    tested_auto = passed + failed + manual_review_checked

    level_a = [c for c in criteria_results if c["level"] == "A"]
    level_aa = [c for c in criteria_results if c["level"] == "AA"]

    principles_breakdown = {}
    for principle in ("Perceivable", "Operable", "Understandable", "Robust"):
        subset = [c for c in criteria_results if c["principle"] == principle]
        principles_breakdown[principle] = {
            "total": len(subset),
            "pass": sum(1 for c in subset if c["status"] == "PASS"),
            "fail": sum(1 for c in subset if c["status"] == "FAIL"),
            "manual_checked": sum(
                1 for c in subset if c["status"] == "MANUAL_REVIEW" and c["tested_automatically"]
            ),
            "not_evaluated": sum(
                1 for c in subset if c["status"] == "MANUAL_REVIEW" and not c["tested_automatically"]
            ),
            "manual": sum(1 for c in subset if c["status"] == "MANUAL_REVIEW"),
            "untested_auto": sum(1 for c in subset if not c["tested_automatically"]),
        }

    wcag22_aa_items = [c for c in criteria_results if c["is_wcag_22_new"]]
    wcag22_all_9 = wcag22_aa_items + [
        {**item, "page_url": sig["page_url"]} for item in WCAG_22_AAA_ADDITIONS
    ]

    summary = {
        "standard": WCAG_STANDARD,
        "total_criteria": total,
        "level_a_total": len(level_a),
        "level_aa_total": len(level_aa),
        "level_a_passed": sum(1 for c in level_a if c["status"] == "PASS"),
        "level_a_failed": sum(1 for c in level_a if c["status"] == "FAIL"),
        "level_a_manual": sum(1 for c in level_a if c["status"] == "MANUAL_REVIEW"),
        "level_a_automated": sum(1 for c in level_a if c["tested_automatically"]),
        "level_aa_passed": sum(1 for c in level_aa if c["status"] == "PASS"),
        "level_aa_failed": sum(1 for c in level_aa if c["status"] == "FAIL"),
        "level_aa_manual": sum(1 for c in level_aa if c["status"] == "MANUAL_REVIEW"),
        "level_aa_automated": sum(1 for c in level_aa if c["tested_automatically"]),
        "passed_criteria": passed,
        "failed_criteria": failed,
        "manual_review_checked": manual_review_checked,
        "not_evaluated_criteria": not_evaluated,
        "manual_review_criteria": manual,
        "tested_automatically_criteria": tested_auto,
        "untested_criteria": not_evaluated,
        "automated_coverage_pct": round((tested_auto / total) * 100, 1) if total > 0 else 0.0,
        "principles": principles_breakdown,
    }

    return {
        "standard": WCAG_STANDARD,
        "summary": summary,
        "criteria_results": criteria_results,
        "wcag_22_additions": wcag22_all_9,
        "obsolete_criteria": OBSOLETE_CRITERIA,
        "dom_signals": {
            "heading_skips": sig["heading_skips"],
            "zoom_locked_meta": _snippet(sig["zoom_locked_meta"]) if sig["zoom_locked_meta"] is not None else "",
            "positive_tabindex_count": len(sig["positive_tabindex"]),
            "clickable_non_interactive_count": len(sig["clickable_non_interactive"]),
            "focus_outline_hidden": sig["focus_outline_hidden"],
            "meta_refresh_count": len(sig["meta_refresh"]),
            "motion_bad_count": len(sig["motion_bad"]),
            "has_skip_link": sig["has_skip_link"],
            "has_main_landmark": sig["has_main_landmark"],
            "personal_inputs_missing_ac": [_snippet(x) for x in sig["personal_inputs_missing_ac"]],
            "label_in_name_mismatches": [( _snippet(e), v, a ) for e, v, a in sig["label_in_name_mismatches"]],
            "iframes_missing_title": [_snippet(x) for x in sig["iframes_missing_title"]],
            "duplicate_ids": [(i, _snippet(e)) for i, e in sig["duplicate_ids"]],
            "tables_missing_th": [_snippet(x) for x in sig["tables_missing_th"]],
            "blocked_pw_inputs": [_snippet(x) for x in sig["blocked_pw_inputs"]],
            "videos_without_captions": [_snippet(x) for x in sig["videos_without_captions"]],
        },
    }
