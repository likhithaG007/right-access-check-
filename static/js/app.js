/* Right Access Check AI - Sidebar, Scan Progress, SVG Charts, AccessAI Chat & Remediation Split View */

(function () {
    "use strict";

    function initMobileSidebar() {
        var menuBtn = document.getElementById("mobileMenuBtn");
        var sidebar = document.getElementById("appSidebar");
        var backdrop = document.getElementById("sidebarBackdrop");

        if (!menuBtn || !sidebar || !backdrop) {
            return;
        }

        function toggleMenu(open) {
            sidebar.classList.toggle("open", open);
            backdrop.classList.toggle("open", open);
            menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
        }

        menuBtn.addEventListener("click", function () {
            toggleMenu(!sidebar.classList.contains("open"));
        });

        backdrop.addEventListener("click", function () {
            toggleMenu(false);
        });
    }

    function initScanModeTabs() {
        var tabBar = document.querySelector("[data-scan-mode-tabs]");
        if (!tabBar) {
            return;
        }
        var tabs = Array.prototype.slice.call(tabBar.querySelectorAll("[data-scan-tab]"));
        if (!tabs.length) {
            return;
        }

        function activateTab(targetMode, shouldFocus) {
            tabs.forEach(function (tab) {
                var isMatch = tab.getAttribute("data-scan-tab") === targetMode;
                var panelId = tab.getAttribute("aria-controls");
                var panel = panelId ? document.getElementById(panelId) : null;
                tab.classList.toggle("active", isMatch);
                tab.setAttribute("aria-selected", isMatch ? "true" : "false");
                tab.setAttribute("tabindex", isMatch ? "0" : "-1");
                if (panel) {
                    if (isMatch) {
                        panel.removeAttribute("hidden");
                    } else {
                        panel.setAttribute("hidden", "");
                    }
                }
                if (isMatch && shouldFocus) {
                    tab.focus();
                }
            });
        }

        tabs.forEach(function (tab, index) {
            tab.addEventListener("click", function () {
                activateTab(tab.getAttribute("data-scan-tab"), false);
            });
            tab.addEventListener("keydown", function (e) {
                if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
                    e.preventDefault();
                    var dir = e.key === "ArrowRight" ? 1 : -1;
                    var nextIndex = (index + dir + tabs.length) % tabs.length;
                    activateTab(tabs[nextIndex].getAttribute("data-scan-tab"), true);
                }
            });
        });
    }

    function initScanLoading() {
        initScanModeTabs();

        var forms = document.querySelectorAll("[data-scan-form]");
        forms.forEach(function (form) {
            var input = form.querySelector("input[name='website']");
            var clearBtn = form.querySelector("[data-clear-url]");
            if (clearBtn && input) {
                clearBtn.addEventListener("click", function () {
                    input.value = "";
                    input.focus();
                });
            }
            form.addEventListener("submit", function () {
                if (input) {
                    input.value = (input.value || "").trim();
                    if (window.console && typeof window.console.debug === "function") {
                        window.console.debug("[RightAccessCheck] Submitting scan URL:", input.value);
                    }
                }
                var btn = form.querySelector("button[type='submit']");
                var banner = form.querySelector("[data-loading-banner]");
                var progressStep = form.querySelector("[data-scan-progress-step]");
                if (btn) {
                    btn.disabled = true;
                    btn.textContent = "Scanning...";
                }
                if (banner) {
                    banner.classList.add("visible");
                }
                if (progressStep) {
                    progressStep.textContent = "Verifying URL reachability and crawling rendered DOM (please wait)...";
                }
            });
        });

        var htmlForms = document.querySelectorAll("[data-html-scan-form]");
        htmlForms.forEach(function (form) {
            var textarea = form.querySelector("textarea[name='supplied_html']");
            var clearHtmlBtn = form.querySelector("[data-clear-html]");
            var charCount = form.querySelector("[data-html-char-count]");
            var langSelect = form.querySelector("[data-source-language]");
            var langLabel = form.querySelector("[data-source-code-label]");
            var coverageBox = form.querySelector("[data-source-coverage-box]");
            var fileInput = form.querySelector("[data-source-file-input]");
            var fileLabel = form.querySelector("[data-source-file-label]");
            var metaScript = form.querySelector("#sourceLangMetaJson");
            var langMetaMap = {};

            if (metaScript) {
                try {
                    var parsedList = JSON.parse(metaScript.textContent || "[]");
                    parsedList.forEach(function (item) {
                        if (item && item.key) {
                            langMetaMap[item.key] = item;
                        }
                    });
                } catch (err) {
                    langMetaMap = {};
                }
            }

            function syncLanguageUI() {
                if (!langSelect) {
                    return;
                }
                var key = langSelect.value || "html";
                var info = langMetaMap[key];
                if (!info) {
                    return;
                }
                if (langLabel) {
                    langLabel.textContent = info.label + " Source Code";
                }
                if (coverageBox) {
                    coverageBox.innerHTML = "";
                    var strongEl = document.createElement("strong");
                    strongEl.textContent = "Analysis Coverage (" + info.label + "): ";
                    var spanEl = document.createElement("span");
                    spanEl.textContent = info.coverage_summary || "";
                    coverageBox.appendChild(strongEl);
                    coverageBox.appendChild(spanEl);
                }
                if (fileInput && info.accept) {
                    fileInput.setAttribute("accept", info.accept);
                }
                if (fileLabel && info.extensions) {
                    fileLabel.textContent =
                        "Or Upload " + info.extensions.join(" / ") + " Source File (Optional · Max 2 MB)";
                }
            }

            if (langSelect) {
                syncLanguageUI();
                langSelect.addEventListener("change", syncLanguageUI);
            }

            function updateCharCount() {
                if (!charCount || !textarea) {
                    return;
                }
                var len = (textarea.value || "").length;
                charCount.textContent = len.toLocaleString() + (len === 1 ? " character" : " characters");
            }

            if (textarea) {
                updateCharCount();
                textarea.addEventListener("input", updateCharCount);
            }

            if (clearHtmlBtn && textarea) {
                clearHtmlBtn.addEventListener("click", function () {
                    textarea.value = "";
                    updateCharCount();
                    textarea.focus();
                });
            }

            form.addEventListener("submit", function () {
                var btn = form.querySelector("button[type='submit']");
                var banner = form.querySelector("[data-loading-banner]");
                var progressStep = form.querySelector("[data-scan-progress-step]");
                if (btn) {
                    btn.disabled = true;
                    btn.textContent = "Analyzing Code...";
                }
                if (banner) {
                    banner.classList.add("visible");
                }
                if (progressStep) {
                    var selectedText = (langSelect && langMetaMap[langSelect.value])
                        ? langMetaMap[langSelect.value].label
                        : "source code";
                    progressStep.textContent =
                        "Validating " + selectedText + " statically without code execution or external requests...";
                }
            });
        });

        // Reset disabled state if browser restores page from back-forward cache (bfcache)
        window.addEventListener("pageshow", function () {
            forms.forEach(function (form) {
                var btn = form.querySelector("button[type='submit']");
                var banner = form.querySelector("[data-loading-banner]");
                if (btn && btn.disabled) {
                    btn.disabled = false;
                    btn.textContent = "Analyse Website →";
                }
                if (banner) {
                    banner.classList.remove("visible");
                }
            });
            htmlForms.forEach(function (form) {
                var btn = form.querySelector("button[type='submit']");
                var banner = form.querySelector("[data-loading-banner]");
                if (btn && btn.disabled) {
                    btn.disabled = false;
                    btn.textContent = "Analyze Source Code →";
                }
                if (banner) {
                    banner.classList.remove("visible");
                }
            });
        });
    }

    function renderAccessibilityDonut(container) {
        var passCount = Number(container.getAttribute("data-pass") || 0);
        var failCount = Number(container.getAttribute("data-fail") || 0);
        var manualCount = Number(container.getAttribute("data-manual") || 0);
        var total = passCount + failCount + manualCount;

        if (total === 0) {
            container.innerHTML = "<p style='color:#B7BED3;font-size:13px;'>No accessibility checks recorded.</p>";
            return;
        }

        var segments = [
            { label: "Passed", value: passCount, color: "#10B981" },
            { label: "Failed", value: failCount, color: "#F43F5E" },
            { label: "Manual Review", value: manualCount, color: "#F59E0B" }
        ];

        var size = 186;
        var stroke = 26;
        var radius = (size - stroke) / 2;
        var circumference = 2 * Math.PI * radius;
        var offset = 0;

        var circles = segments.map(function (seg) {
            var frac = seg.value / total;
            var dash = frac * circumference;
            var pct = ((frac * 100).toFixed(1));
            var svgCircle =
                '<circle cx="' + (size / 2) + '" cy="' + (size / 2) + '" r="' + radius + '" ' +
                'fill="none" stroke="' + seg.color + '" stroke-width="' + stroke + '" ' +
                'stroke-dasharray="' + dash.toFixed(2) + ' ' + circumference.toFixed(2) + '" ' +
                'stroke-dashoffset="' + (-offset).toFixed(2) + '" ' +
                'transform="rotate(-90 ' + (size / 2) + ' ' + (size / 2) + ')">' +
                '<title>' + seg.label + ': ' + seg.value + ' (' + pct + '%)</title>' +
                '</circle>';
            offset += dash;
            return svgCircle;
        }).join("");

        container.innerHTML =
            '<svg width="' + size + '" height="' + size + '" viewBox="0 0 ' + size + ' ' + size + '" role="img" aria-label="Accessibility Results Donut Chart">' +
            '<circle cx="' + (size / 2) + '" cy="' + (size / 2) + '" r="' + radius + '" fill="none" stroke="#2D335B" stroke-width="' + stroke + '"></circle>' +
            circles +
            '<text x="50%" y="47%" text-anchor="middle" font-size="25" font-weight="800" fill="#F8FAFC">' + total + '</text>' +
            '<text x="50%" y="61%" text-anchor="middle" font-size="11" font-weight="600" fill="#B7BED3">Total Checks</text>' +
            '</svg>';
    }

    function renderCategoryBarChart(container) {
        var raw = container.getAttribute("data-categories");
        if (!raw) {
            return;
        }

        var categories;
        try {
            categories = JSON.parse(raw);
        } catch (err) {
            return;
        }

        var maxVal = 4;
        categories.forEach(function (cat) {
            maxVal = Math.max(maxVal, cat.pass + cat.fail + cat.manual);
        });

        var width = 380;
        var height = 200;
        var leftPad = 38;
        var topPad = 14;
        var chartHeight = 142;
        var barWidth = 54;
        var gap = 48;
        var startX = 68;

        var gridLines = [0, 0.5, 1].map(function (frac) {
            var y = topPad + chartHeight - frac * chartHeight;
            var tickVal = Math.round(frac * maxVal);
            return (
                '<line x1="' + leftPad + '" y1="' + y.toFixed(1) + '" x2="' + (width - 18) + '" y2="' + y.toFixed(1) + '" stroke="#2D335B" stroke-width="1"></line>' +
                '<text x="' + (leftPad - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end" font-size="10" fill="#B7BED3">' + tickVal + '</text>'
            );
        }).join("");

        var bars = categories.map(function (cat, idx) {
            var x = startX + idx * (barWidth + gap);
            var yCursor = topPad + chartHeight;
            var total = cat.pass + cat.fail + cat.manual;

            function rectFor(val, color, statusLabel) {
                if (!val) {
                    return "";
                }
                var h = Math.max(4, (val / maxVal) * chartHeight);
                yCursor -= h;
                return (
                    '<rect x="' + x + '" y="' + yCursor.toFixed(1) + '" width="' + barWidth + '" height="' + h.toFixed(1) + '" rx="4" fill="' + color + '">' +
                    '<title>' + escapeHtml(cat.name) + ' - ' + statusLabel + ': ' + val + '</title>' +
                    '</rect>'
                );
            }

            var stacked =
                rectFor(cat.pass, "#10B981", "Passed") +
                rectFor(cat.manual, "#F59E0B", "Manual Review") +
                rectFor(cat.fail, "#F43F5E", "Failed");

            var catColor = cat.color || "#8B5CF6";
            var accentStrip = '<rect x="' + x + '" y="' + (topPad + chartHeight + 4) + '" width="' + barWidth + '" height="4" rx="2" fill="' + escapeHtml(catColor) + '"></rect>';
            var totalLabel = '<text x="' + (x + barWidth / 2) + '" y="' + Math.max(10, yCursor - 4).toFixed(1) + '" text-anchor="middle" font-size="11" font-weight="700" fill="#F8FAFC">' + total + '</text>';
            var label = '<text x="' + (x + barWidth / 2) + '" y="' + (height - 10) + '" text-anchor="middle" font-size="11.5" font-weight="600" fill="#B7BED3">' + escapeHtml(cat.name) + '</text>';
            return stacked + accentStrip + totalLabel + label;
        }).join("");

        container.innerHTML =
            '<svg width="100%" viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="Analyzer Comparison Stacked Bar Chart">' +
            gridLines +
            bars +
            '</svg>';
    }

    function renderHorizontalIssueChart(container) {
        var raw = container.getAttribute("data-issues");
        var items = [];
        if (raw) {
            try {
                items = JSON.parse(raw);
            } catch (err) {
                items = [];
            }
        }

        if (!Array.isArray(items) || items.length === 0) {
            container.innerHTML = '<p style="color:#B7BED3;font-size:13px;padding:18px 0;">No failed accessibility issue categories recorded yet.</p>';
            return;
        }

        var maxCount = 1;
        items.forEach(function (it) {
            maxCount = Math.max(maxCount, Number(it.count || 0));
        });

        var palette = ["#8B5CF6", "#3B82F6", "#22D3EE", "#F43F5E", "#F59E0B", "#10B981"];
        var rows = items.map(function (it, idx) {
            var count = Number(it.count || 0);
            var pct = Math.max(6, Math.round((count / maxCount) * 100));
            var barColor = palette[idx % palette.length];
            var safeLabel = escapeHtml(it.label || "Other");
            return (
                '<div class="horiz-bar-row" title="' + safeLabel + ': ' + count + ' issue(s)">' +
                '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + safeLabel + '</span>' +
                '<div class="horiz-bar-track"><div class="horiz-bar-fill" style="width:' + pct + '%;background:' + barColor + ';"></div></div>' +
                '<span style="text-align:right;color:#F8FAFC;">' + count + '</span>' +
                '</div>'
            );
        }).join("");

        container.innerHTML = '<div class="horiz-bar-list" role="img" aria-label="Issue Distribution Horizontal Bar Chart">' + rows + '</div>';
    }

    function renderScanTrendsChart(container) {
        var raw = container.getAttribute("data-trends");
        var trends = [];
        if (raw) {
            try {
                trends = JSON.parse(raw);
            } catch (err) {
                trends = [];
            }
        }

        if (!Array.isArray(trends) || trends.length < 2) {
            container.innerHTML = '<p style="color:#B7BED3;font-size:13px;padding:18px 0;">Insufficient history yet: scan at least 2 websites to view accessibility trends over time.</p>';
            return;
        }

        var width = 400;
        var height = 190;
        var leftPad = 40;
        var rightPad = 20;
        var topPad = 16;
        var chartH = 128;
        var chartW = width - leftPad - rightPad;

        var grid = [0, 50, 100].map(function (val) {
            var y = topPad + chartH - (val / 100) * chartH;
            return (
                '<line x1="' + leftPad + '" y1="' + y.toFixed(1) + '" x2="' + (width - rightPad) + '" y2="' + y.toFixed(1) + '" stroke="#2D335B" stroke-width="1"></line>' +
                '<text x="' + (leftPad - 6) + '" y="' + (y + 3).toFixed(1) + '" text-anchor="end" font-size="10" fill="#B7BED3">' + val + '%</text>'
            );
        }).join("");

        var pts = trends.map(function (t, idx) {
            var x = trends.length === 1 ? leftPad + chartW / 2 : leftPad + (idx / (trends.length - 1)) * chartW;
            var rate = Math.max(0, Math.min(100, Number(t.pass_rate || 0)));
            var y = topPad + chartH - (rate / 100) * chartH;
            return { x: x, y: y, rate: rate, label: t.label || ("Scan " + (idx + 1)), issues: t.issues || 0 };
        });

        var linePath = pts.map(function (p, i) {
            return (i === 0 ? "M " : "L ") + p.x.toFixed(1) + " " + p.y.toFixed(1);
        }).join(" ");

        var baseY = topPad + chartH;
        var areaPath = linePath + " L " + pts[pts.length - 1].x.toFixed(1) + " " + baseY + " L " + pts[0].x.toFixed(1) + " " + baseY + " Z";

        var circlesAndLabels = pts.map(function (p) {
            return (
                '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="4.5" fill="#22D3EE" stroke="#101326" stroke-width="2">' +
                '<title>' + escapeHtml(p.label) + ': ' + p.rate + '% pass rate (' + p.issues + ' issues)</title>' +
                '</circle>' +
                '<text x="' + p.x.toFixed(1) + '" y="' + (height - 12) + '" text-anchor="middle" font-size="9.5" font-weight="600" fill="#B7BED3">' + escapeHtml(p.label.slice(0, 14)) + '</text>'
            );
        }).join("");

        container.innerHTML =
            '<svg width="100%" viewBox="0 0 ' + width + ' ' + height + '" role="img" aria-label="Scan Trends Line and Area Chart">' +
            '<defs><linearGradient id="trendAreaGrad" x1="0" y1="0" x2="0" y2="1">' +
            '<stop offset="0%" stop-color="#8B5CF6" stop-opacity="0.30"/>' +
            '<stop offset="100%" stop-color="#8B5CF6" stop-opacity="0.02"/>' +
            '</linearGradient></defs>' +
            grid +
            '<path d="' + areaPath + '" fill="url(#trendAreaGrad)"></path>' +
            '<path d="' + linePath + '" fill="none" stroke="#8B5CF6" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"></path>' +
            circlesAndLabels +
            '</svg>';
    }

    function escapeHtml(text) {
        return String(text || "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function formatProseHtml(raw) {
        var escaped = escapeHtml(raw || "").trim();
        if (!escaped) {
            return "";
        }
        return escaped
            .replace(/^###\s+(.+)$/gm, '<strong style="display:block;margin:8px 0 4px;color:#F8FAFC;">$1</strong>')
            .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
            .replace(/`([^`\n]+)`/g, '<code class="chat-inline-code">$1</code>')
            .replace(/\r?\n/g, "<br>");
    }

    function makeCodeBlockHtml(lang, code) {
        var safeLang = escapeHtml((lang || "code").trim() || "code");
        var safeCode = escapeHtml((code || "").replace(/\r?\n$/, ""));
        return (
            '<div class="chat-code-block">' +
            '<div class="chat-code-head">' +
            '<span class="chat-code-lang">' + safeLang + "</span>" +
            '<button type="button" class="copy-code-btn" data-copy-code>Copy Code</button>' +
            "</div>" +
            "<pre><code>" + safeCode + "</code></pre>" +
            "</div>"
        );
    }

    function buildLearningBadgeRow(label, badgeClass, iconChar, bodyHtml) {
        return (
            '<div class="ai-section-row">' +
            '<span class="ai-section-badge ' + badgeClass + '" aria-hidden="true">' + iconChar + '</span>' +
            '<div style="min-width:0;flex:1;">' +
            '<strong style="color:#F8FAFC;font-size:13px;">' + escapeHtml(label) + '</strong>' +
            '<div style="margin-top:2px;">' + bodyHtml + '</div>' +
            '</div>' +
            '</div>'
        );
    }

    function formatAssistantMarkdown(text) {
        var source = String(text || "");

        // Detect structured Before/After fenced blocks to render side-by-side Before -> After cards
        var baRegex = /\*\*Before:\*\*\s*```([a-zA-Z0-9_-]*)\r?\n?([\s\S]*?)```\s*\*\*After:\*\*\s*```([a-zA-Z0-9_-]*)\r?\n?([\s\S]*?)```/gi;
        var htmlParts = [];
        var lastIdx = 0;
        var match;

        function renderProseSegment(rawProse) {
            var trimmed = String(rawProse || "").trim();
            if (!trimmed) {
                return "";
            }
            var explainMatch = /\*\*Code explanation:\*\*\s*([\s\S]*?)(?=\n\*\*[A-Z][^\n*]+:\*\*|$)/i.exec(trimmed);
            var out = "";

            if (/^\*\*(Problem|Why it matters|Steps|Code explanation|Expected result):\*\*/im.test(trimmed)) {
                var sections = trimmed.split(/(?=\*\*(?:Problem|Why it matters|Steps|Code explanation|Expected result):\*\*)/i);
                var cards = [];
                sections.forEach(function (sec) {
                    var s = sec.trim();
                    if (!s) {
                        return;
                    }
                    var m = /^\*\*([^:*]+):\*\*\s*([\s\S]*)$/i.exec(s);
                    if (!m) {
                        cards.push('<div style="margin-bottom:6px;">' + formatProseHtml(s) + '</div>');
                        return;
                    }
                    var heading = m[1].trim();
                    var lower = heading.toLowerCase();
                    var body = formatProseHtml(m[2]);
                    if (lower === "problem") {
                        cards.push(buildLearningBadgeRow("Problem detected", "ai-badge-problem", "!", body));
                    } else if (lower === "why it matters") {
                        cards.push(buildLearningBadgeRow("Why it matters", "ai-badge-why", "?", body));
                    } else if (lower === "steps") {
                        cards.push(buildLearningBadgeRow("Step-by-step solution", "ai-badge-steps", "✓", body));
                    } else if (lower === "code explanation") {
                        cards.push('<details class="ai-explain-details"><summary>Code explanation (expand)</summary><div style="margin-top:6px;">' + body + '</div></details>');
                    } else if (lower === "expected result") {
                        cards.push(buildLearningBadgeRow("Expected result", "ai-badge-result", "★", body));
                    } else {
                        cards.push('<div style="margin-bottom:6px;">' + formatProseHtml(s) + '</div>');
                    }
                });
                return '<div class="ai-learning-card">' + cards.join("") + '</div>';
            }

            if (explainMatch) {
                var beforeExp = trimmed.slice(0, explainMatch.index).trim();
                var expBody = explainMatch[1].trim();
                var afterExp = trimmed.slice(explainMatch.index + explainMatch[0].length).trim();
                if (beforeExp) {
                    out += '<div style="margin-bottom:6px;">' + formatProseHtml(beforeExp) + '</div>';
                }
                out += '<details class="ai-explain-details" style="margin:6px 0;"><summary>Code explanation (expand)</summary><div style="margin-top:6px;">' + formatProseHtml(expBody) + '</div></details>';
                if (afterExp) {
                    out += '<div style="margin-top:6px;">' + formatProseHtml(afterExp) + '</div>';
                }
                return out;
            }

            return '<div style="margin-bottom:6px;">' + formatProseHtml(trimmed) + '</div>';
        }

        function renderStandardSegments(chunk) {
            var segments = chunk.split(/```([a-zA-Z0-9_-]*)\r?\n?([\s\S]*?)```/g);
            var out = "";
            for (var i = 0; i < segments.length; i += 3) {
                out += renderProseSegment(segments[i]);
                if (i + 2 < segments.length) {
                    out += makeCodeBlockHtml(segments[i + 1], segments[i + 2]);
                }
            }
            return out;
        }

        while ((match = baRegex.exec(source)) !== null) {
            if (match.index > lastIdx) {
                htmlParts.push(renderStandardSegments(source.slice(lastIdx, match.index)));
            }
            var beforeCode = escapeHtml((match[2] || "").replace(/\r?\n$/, ""));
            var afterCode = escapeHtml((match[4] || "").replace(/\r?\n$/, ""));
            htmlParts.push(
                '<div class="chat-before-after-row">' +
                '<div class="chat-ba-card chat-ba-before">' +
                '<div class="chat-ba-head"><span>✕ Before</span><button type="button" class="copy-code-btn" data-copy-code>Copy</button></div>' +
                "<pre><code>" + beforeCode + "</code></pre>" +
                "</div>" +
                '<div class="chat-ba-arrow" aria-hidden="true">→</div>' +
                '<div class="chat-ba-card chat-ba-after">' +
                '<div class="chat-ba-head"><span>✓ After</span><button type="button" class="copy-code-btn" data-copy-code>Copy</button></div>' +
                "<pre><code>" + afterCode + "</code></pre>" +
                "</div>" +
                "</div>"
            );
            lastIdx = baRegex.lastIndex;
        }

        if (lastIdx < source.length) {
            htmlParts.push(renderStandardSegments(source.slice(lastIdx)));
        }

        return htmlParts.join("");
    }

    function attachCopyHandlers(root) {
        var buttons = root.querySelectorAll("[data-copy-code]");
        buttons.forEach(function (btn) {
            btn.addEventListener("click", function () {
                var container = btn.closest(".chat-ba-card, .chat-code-block");
                var codeEl = container ? container.querySelector("code") : null;
                if (!codeEl || !navigator.clipboard) {
                    return;
                }
                navigator.clipboard.writeText(codeEl.textContent || "").then(function () {
                    var orig = btn.textContent;
                    btn.textContent = "Copied!";
                    setTimeout(function () { btn.textContent = orig; }, 1400);
                });
            });
        });
    }

    function initAccessAIChat() {
        var thread = document.getElementById("chatMessages");
        var form = document.getElementById("assistantChatForm");
        var input = document.getElementById("chatMessageInput");
        var sendBtn = document.getElementById("chatSendBtn");
        var clearBtn = document.getElementById("clearChatBtn");
        var loadingBanner = document.getElementById("chatLoadingIndicator");
        var errorBanner = document.getElementById("chatErrorBanner");
        var scanIdEl = document.getElementById("chatScanId");
        var charCountEl = document.getElementById("chatCharCount");

        if (!thread || !form || !input || !scanIdEl) {
            return;
        }

        var scanId = scanIdEl.value;
        var maxLen = Number(input.getAttribute("maxlength") || 2000);

        function updateCharCount() {
            if (charCountEl) {
                charCountEl.textContent = input.value.length + " / " + maxLen + " characters";
            }
        }

        input.addEventListener("input", updateCharCount);
        updateCharCount();

        function showError(msg) {
            if (!errorBanner) {
                return;
            }
            if (msg) {
                errorBanner.textContent = msg;
                errorBanner.style.display = "block";
            } else {
                errorBanner.textContent = "";
                errorBanner.style.display = "none";
            }
        }

        function setBusy(busy) {
            if (sendBtn) {
                sendBtn.disabled = busy;
                sendBtn.textContent = busy ? "Thinking..." : "Send →";
            }
            if (loadingBanner) {
                loadingBanner.classList.toggle("visible", busy);
            }
        }

        function renderHistory(history) {
            thread.innerHTML = "";
            if (!history || history.length === 0) {
                var empty = document.createElement("div");
                empty.className = "chat-empty-state";
                empty.textContent = "Ask a question below or pick a quick prompt to explore your scan findings.";
                thread.appendChild(empty);
                return;
            }

            history.forEach(function (item) {
                var msgDiv = document.createElement("div");
                var isUser = item.role === "user";
                msgDiv.className = "chat-msg " + (isUser ? "chat-msg-user" : "chat-msg-assistant");

                var headerDiv = document.createElement("div");
                headerDiv.className = "chat-msg-header";

                if (!isUser) {
                    var avatar = document.createElement("span");
                    avatar.className = "chat-avatar";
                    avatar.textContent = "✦";
                    headerDiv.appendChild(avatar);
                }

                var roleDiv = document.createElement("span");
                roleDiv.className = "chat-msg-role";
                roleDiv.textContent = isUser ? "You" : "AccessAI Assistant";
                headerDiv.appendChild(roleDiv);
                msgDiv.appendChild(headerDiv);

                var bodyDiv = document.createElement("div");
                if (isUser) {
                    bodyDiv.textContent = item.content || "";
                } else {
                    bodyDiv.innerHTML = formatAssistantMarkdown(item.content || "");
                    attachCopyHandlers(bodyDiv);
                }
                msgDiv.appendChild(bodyDiv);
                thread.appendChild(msgDiv);
            });

            thread.scrollTop = thread.scrollHeight;
        }

        var initialScript = document.getElementById("initialChatHistory");
        if (initialScript && initialScript.textContent) {
            try {
                var parsed = JSON.parse(initialScript.textContent);
                if (Array.isArray(parsed) && parsed.length > 0) {
                    renderHistory(parsed);
                }
            } catch (err) {
                // Keep server-rendered empty state
            }
        }

        function sendQuestion(text) {
            var trimmed = String(text || "").trim();
            if (!trimmed) {
                showError("Please enter a question for AccessAI Assistant.");
                return;
            }
            if (trimmed.length > maxLen) {
                showError("Message exceeds maximum length of " + maxLen + " characters.");
                return;
            }

            showError("");
            setBusy(true);

            fetch("/api/chat", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ scan_id: scanId, message: trimmed })
            })
                .then(function (resp) {
                    return resp.text().then(function (rawBody) {
                        try {
                            return { ok: resp.ok, status: resp.status, data: JSON.parse(rawBody) };
                        } catch (e) {
                            return {
                                ok: false,
                                status: resp.status,
                                data: { ok: false, error: "Unexpected server response (HTTP " + resp.status + ")." }
                            };
                        }
                    });
                })
                .then(function (result) {
                    if (!result.data || !result.data.ok) {
                        showError((result.data && result.data.error) || "Unable to get a response from AccessAI Assistant.");
                        return;
                    }
                    input.value = "";
                    updateCharCount();
                    renderHistory(result.data.chat_history || []);
                })
                .catch(function () {
                    showError("Network error communicating with AccessAI Assistant.");
                })
                .finally(function () {
                    setBusy(false);
                });
        }

        form.addEventListener("submit", function (event) {
            event.preventDefault();
            sendQuestion(input.value);
        });

        var chips = document.querySelectorAll("[data-suggested-question]");
        chips.forEach(function (chip) {
            chip.addEventListener("click", function () {
                var q = chip.getAttribute("data-suggested-question");
                input.value = q;
                updateCharCount();
                sendQuestion(q);
            });
        });

        if (clearBtn) {
            clearBtn.addEventListener("click", function () {
                showError("");
                fetch("/api/chat", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ scan_id: scanId, action: "clear" })
                })
                    .then(function (resp) { return resp.json(); })
                    .then(function (data) {
                        if (data && data.ok) {
                            renderHistory([]);
                        } else {
                            showError((data && data.error) || "Unable to clear conversation.");
                        }
                    })
                    .catch(function () {
                        showError("Network error clearing conversation.");
                    });
            });
        }
    }

    function initRemediationWorkspace() {
        var aiForms = document.querySelectorAll("[data-generate-ai-form]");
        var aiLoadingBanner = document.getElementById("remediationAiLoadingBanner");
        aiForms.forEach(function (aiForm) {
            aiForm.addEventListener("submit", function () {
                var btn = aiForm.querySelector("[data-ai-submit-btn]");
                if (btn) {
                    btn.disabled = true;
                    btn.textContent = "Generating AI suggestions...";
                }
                if (aiLoadingBanner) {
                    aiLoadingBanner.classList.add("visible");
                }
            });
        });

        var leftItems = document.querySelectorAll("[data-issue-select]");
        var previewCards = document.querySelectorAll("[data-issue-preview]");
        if (!leftItems.length || !previewCards.length) {
            return;
        }

        function selectIndex(idx) {
            leftItems.forEach(function (el) {
                el.classList.toggle("selected-issue", el.getAttribute("data-issue-select") === idx);
            });
            previewCards.forEach(function (card) {
                var match = card.getAttribute("data-issue-preview") === idx;
                card.style.display = match ? "block" : "none";
            });
        }

        leftItems.forEach(function (el) {
            el.addEventListener("click", function () {
                selectIndex(el.getAttribute("data-issue-select"));
            });
            el.addEventListener("keydown", function (e) {
                if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    selectIndex(el.getAttribute("data-issue-select"));
                }
            });
        });

        // Show first issue by default on interactive view
        selectIndex(leftItems[0].getAttribute("data-issue-select"));

        // Approve Fix & Reject buttons sync the active issue's checkbox cleanly
        document.querySelectorAll("[data-approve-single]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var idx = btn.getAttribute("data-approve-single");
                var cb = document.querySelector('input[name="approve_' + idx + '"]');
                if (cb) {
                    cb.checked = true;
                }
                var badge = document.querySelector('[data-issue-select="' + idx + '"] [data-approval-tag]');
                if (badge) {
                    badge.textContent = "Approved";
                    badge.className = "status-badge status-pass";
                }
            });
        });

        document.querySelectorAll("[data-reject-single]").forEach(function (btn) {
            btn.addEventListener("click", function () {
                var idx = btn.getAttribute("data-reject-single");
                var cb = document.querySelector('input[name="approve_' + idx + '"]');
                if (cb) {
                    cb.checked = false;
                }
                var badge = document.querySelector('[data-issue-select="' + idx + '"] [data-approval-tag]');
                if (badge) {
                    badge.textContent = "Rejected";
                    badge.className = "status-badge status-fail";
                }
            });
        });
    }

    document.addEventListener("DOMContentLoaded", function () {
        initMobileSidebar();
        initScanLoading();

        var donut = document.getElementById("accessibilityDonutChart");
        if (donut) {
            renderAccessibilityDonut(donut);
        }

        var bar = document.getElementById("categoryComparisonChart");
        if (bar) {
            renderCategoryBarChart(bar);
        }

        var issueChart = document.getElementById("issueDistributionChart");
        if (issueChart) {
            renderHorizontalIssueChart(issueChart);
        }

        var trendChart = document.getElementById("scanTrendsChart");
        if (trendChart) {
            renderScanTrendsChart(trendChart);
        }

        initAccessAIChat();
        initRemediationWorkspace();
    });
})();
