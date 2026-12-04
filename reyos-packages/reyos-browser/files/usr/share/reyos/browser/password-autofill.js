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
        if (input.offsetParent === null && getComputedStyle(input).position !== "fixed") {
            return false;
        }
        return true;
    }

    function formControls(form) {
        return Array.prototype.slice.call(form.querySelectorAll("input"));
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
            var passwordInput = findPasswordInput(form);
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
            setInputValue(passwordInput, credential.password);
        });
    }

    // Sites that draw their sign-in form after the page has loaded (most web
    // apps) got nothing: the forms were only looked at once, at load.
    function fillKnownLoginForms(bridge) {
        var origin = window.location.origin;
        if (!origin || origin === "null") {
            return;
        }
        bridge.credentialsFor(origin, function(result) {
            var credentials = completeCredentials(result);
            if (credentials.length === 0) {
                return;
            }
            fillForms(credentials);
            var pending = false;
            new MutationObserver(function() {
                if (pending) {
                    return;
                }
                pending = true;
                setTimeout(function() {
                    pending = false;
                    fillForms(credentials);
                }, 150);
            }).observe(document.documentElement, { childList: true, subtree: true });
        });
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
            });
        });
    }

    initializeBridge();
})();
