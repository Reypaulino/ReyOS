(function() {
    if (window.__reyosPasswordManagerInstalled) {
        return;
    }
    window.__reyosPasswordManagerInstalled = true;

    function dispatchFilledEvents(input) {
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function setInputValue(input, value) {
        if (!input || !value) {
            return;
        }
        if (input.value === value) {
            return;
        }
        input.focus();
        input.value = value;
        dispatchFilledEvents(input);
    }

    function isVisibleInput(input) {
        if (!input || input.disabled || input.readOnly) {
            return false;
        }
        var style = getComputedStyle(input);
        if (input.offsetParent === null && style.position !== "fixed") {
            return false;
        }
        // Fields a page hides from the person must not receive a password.
        if (style.visibility === "hidden" || style.visibility === "collapse") {
            return false;
        }
        // Opacity multiplies down the tree: a transparent container hides an
        // input whose own opacity is still 1.
        var opacity = 1;
        var depth = 0;
        for (var node = input; node && node.nodeType === 1; node = node.parentElement) {
            if (++depth > 4096) {
                return false;  // absurdly deep tree: don't guess, don't fill
            }
            var value = parseFloat(node === input ? style.opacity : getComputedStyle(node).opacity);
            if (!isNaN(value)) {
                opacity *= value;
            }
            if (opacity < 0.1) {
                return false;
            }
        }
        if (typeof input.getBoundingClientRect === "function") {
            var box = input.getBoundingClientRect();
            if (box.width < 2 || box.height < 2) {
                return false;
            }
        }
        return true;
    }

    // Where a form would send what's typed into it: the form's action, or a
    // submit button's formaction. Saved passwords go only to forms that
    // submit back to the page's own origin (or have no action at all).
    function actionOrigin(value) {
        if (!value) {
            return window.location.origin;
        }
        try {
            var url = new URL(value, document.baseURI || window.location.href);
            if (url.protocol === "javascript:") {
                return window.location.origin;
            }
            return url.origin;
        } catch (error) {
            return null;
        }
    }

    // Every submitter the form owns, including buttons outside it that
    // point at it with form="id" (form.elements lists those too).
    function submitsToSameOrigin(form) {
        var origin = window.location.origin;
        var action = form.getAttribute ? form.getAttribute("action") : null;
        if (actionOrigin(action) !== origin) {
            return false;
        }
        var controls = formControls(form, true);
        // form.elements leaves out <input type=image>, a submitter too.
        if (typeof document.querySelectorAll === "function") {
            Array.prototype.forEach.call(document.querySelectorAll("input[type=image]"), function(image) {
                if (image.form === form) {
                    controls.push(image);
                }
            });
        }
        for (var i = 0; i < controls.length; ++i) {
            var control = controls[i];
            if (control.hasAttribute && control.hasAttribute("formaction")
                    && actionOrigin(control.getAttribute("formaction")) !== origin) {
                return false;
            }
        }
        return true;
    }

    // The controls that really belong to the form (HTML form ownership):
    // inputs nested in it but owned by another form via form="..." are left
    // out, and inputs elsewhere that point at it are included.
    function formControls(form, includeButtons) {
        var elements = form.elements ? Array.prototype.slice.call(form.elements) : [];
        return elements.filter(function(control) {
            var tag = (control.tagName || "").toUpperCase();
            return tag === "INPUT" || (includeButtons && tag === "BUTTON");
        });
    }

    // Filling: only visible fields of forms that submit to this origin.
    function fillablePasswordInput(form) {
        if (!submitsToSameOrigin(form)) {
            return null;
        }
        return findPasswordInput(form);
    }

    function findPasswordInput(form) {
        return formControls(form).find(function(input) {
            return input.type === "password" && isVisibleInput(input);
        }) || null;
    }

    function findUsernameInput(form, passwordInput) {
        var controls = formControls(form).filter(function(input) {
            return isVisibleInput(input);
        });
        var passwordIndex = controls.indexOf(passwordInput);
        for (var i = passwordIndex - 1; i >= 0; --i) {
            var type = (controls[i].type || "text").toLowerCase();
            if (["text", "email", "username", "search", "tel", "url", ""].indexOf(type) !== -1) {
                return controls[i];
            }
        }
        return null;
    }

    function completeCredentials(credentials) {
        if (!Array.isArray(credentials)) {
            return [];
        }
        return credentials.filter(function(entry) {
            return entry && entry.username && entry.password;
        });
    }

    // A user name the page filled in itself (a remembered last user, say)
    // decides the account: its password, or none at all.
    function credentialForForm(credentials, usernameInput) {
        var typed = usernameInput && usernameInput.value ? usernameInput.value.trim() : "";
        if (!typed) {
            return credentials[0] || null;
        }
        return credentials.find(function(entry) {
            return entry.username === typed;
        }) || null;
    }

    function fillForms(credentials) {
        Array.prototype.forEach.call(document.forms, function(form) {
            var passwordInput = fillablePasswordInput(form);
            if (!passwordInput || passwordInput.value || passwordInput.__reyosFilled) {
                return;
            }
            var usernameInput = findUsernameInput(form, passwordInput);
            var credential = credentialForForm(credentials, usernameInput);
            if (!credential) {
                return;
            }
            passwordInput.__reyosFilled = true;
            if (usernameInput && !usernameInput.value) {
                setInputValue(usernameInput, credential.username);
            }
            // Filling the user name fires the page's own input/change
            // handlers, which can move the form elsewhere or swap the field:
            // check again right before the password goes in.
            if (fillablePasswordInput(form) !== passwordInput) {
                return;
            }
            // focus() runs the page's focus handlers too: the last check comes
            // after it, right before the password is assigned.
            passwordInput.focus();
            if (fillablePasswordInput(form) !== passwordInput || passwordInput.value) {
                return;
            }
            // The page's handlers may also have changed the user name: the
            // password must still belong to the account now in the form.
            var currentUser = findUsernameInput(form, passwordInput);
            if (usernameInput) {
                // A user-name field was there: it must still hold this account.
                if (currentUser !== usernameInput || usernameInput.value.trim() !== credential.username) {
                    return;
                }
            } else if (currentUser) {
                return;  // a user-name field appeared meanwhile: don't guess the account
            }
            passwordInput.value = credential.password;
            dispatchFilledEvents(passwordInput);
        });
    }

    // Inspect actual login forms before contacting the wallet. Ordinary
    // browsing, including the start page, must not wake the Secret Service.
    // Read passwords only for a visible empty form, and do not keep the
    // returned credentials alive in a long-lived mutation-observer closure.
    function fillKnownLoginForms(bridge) {
        var origin = window.location.origin;
        if (!origin || origin === "null") {
            return;
        }
        var attempted = new WeakSet();
        var pending = false;
        var inFlight = false;
        var stopped = false;
        var requests = 0;
        var timer = null;
        var observer = null;
        // Hard limit on full-document scans, so a page that changes its DOM
        // constantly can't keep this script busy for its whole lifetime.
        var scans = 0;
        var MAX_SCANS = 40;
        function stop() {
            stopped = true;
            if (observer) observer.disconnect();
            if (timer !== null) clearTimeout(timer);
            document.removeEventListener("focusin", schedule, true);
        }
        function scan() {
            if (stopped || inFlight || requests >= 8) return;
            if (++scans > MAX_SCANS) {
                stop();
                return;
            }
            var candidates = Array.prototype.map.call(document.forms, fillablePasswordInput)
                .filter(function(input) {
                    return input && !input.value && !input.__reyosFilled && !attempted.has(input);
                });
            if (!candidates.length) return;
            candidates.forEach(function(input) { attempted.add(input); });
            requests += 1;
            inFlight = true;
            bridge.credentialsFor(origin, function(result) {
                inFlight = false;
                if (stopped || window.location.origin !== origin) return;
                var credentials = completeCredentials(result);
                if (!credentials.length) {
                    // Unavailable/locked wallet or no saved account: do not
                    // repeatedly ask on every DOM change in this document.
                    stop();
                    return;
                }
                fillForms(credentials);
                // A new form may have appeared while the reply was pending.
                schedule();
                if (requests >= 8) stop();
            });
        }
        function schedule() {
            if (pending || stopped) return;
            pending = true;
            timer = setTimeout(function() {
                pending = false;
                timer = null;
                scan();
            }, 150);
        }
        // Only added nodes that are or contain a form or password field matter;
        // other DOM churn (ads, feeds, animations) doesn't trigger a scan.
        function relevant(node) {
            if (!node || node.nodeType !== 1) return false;
            var tag = (node.tagName || "").toUpperCase();
            if (tag === "FORM" || (tag === "INPUT" && (node.type || "").toLowerCase() === "password")) return true;
            return typeof node.querySelector === "function" && node.querySelector("form, input[type=password]") !== null;
        }
        observer = new MutationObserver(function(records) {
            for (var i = 0; i < records.length; ++i) {
                var added = records[i].addedNodes || [];
                for (var j = 0; j < added.length; ++j) {
                    if (relevant(added[j])) {
                        schedule();
                        return;
                    }
                }
            }
        });
        observer.observe(document.documentElement, { childList: true, subtree: true });
        document.addEventListener("focusin", schedule, true);
        window.addEventListener("pagehide", stop, { once: true });
        scan();
    }

    function submittedCredential(form) {
        var passwordInput = findPasswordInput(form);
        if (!passwordInput || !passwordInput.value) {
            return null;
        }
        var usernameInput = findUsernameInput(form, passwordInput);
        var username = usernameInput ? usernameInput.value.trim() : "";
        if (!username) {
            return null;
        }
        return {
            origin: window.location.origin,
            username: username,
            password: passwordInput.value,
        };
    }

    function attachSubmitReporting(bridge) {
        document.addEventListener(
            "submit",
            function(event) {
                var form = event.target;
                if (!(form instanceof HTMLFormElement) || form.__reyosPasswordSubmitHandled) {
                    return;
                }
                var credential = submittedCredential(form);
                if (!credential || !credential.origin || credential.origin === "null") {
                    return;
                }
                form.__reyosPasswordSubmitHandled = true;
                bridge.reportFormSubmit(credential.origin, credential.username, credential.password);
            },
            true
        );
    }

    function whenReady(callback) {
        if (document.readyState === "loading") {
            document.addEventListener("DOMContentLoaded", callback, { once: true });
        } else {
            callback();
        }
    }

    function initializeBridge() {
        if (typeof qt === "undefined" || !qt.webChannelTransport || typeof QWebChannel === "undefined") {
            return;
        }
        new QWebChannel(qt.webChannelTransport, function(channel) {
            var bridge = channel.objects.passwordBridge;
            if (!bridge) {
                return;
            }
            whenReady(function() {
                fillKnownLoginForms(bridge);
                attachSubmitReporting(bridge);
                // Back/forward cache: the page comes back without reloading, and
                // its pagehide stopped the previous watcher. Start a new one.
                window.addEventListener("pageshow", function(event) {
                    if (event.persisted) {
                        fillKnownLoginForms(bridge);
                    }
                });
            });
        });
    }

    initializeBridge();
})();
