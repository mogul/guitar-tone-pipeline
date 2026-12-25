function (event, funcs) {
    'use strict';

    // Cycle order matches the plugin: state index -> bass(4), drums(2), vocals(1).
    var MIX_BITS = [0, 7, 6, 5, 4, 3, 2, 1];
    var MIX_LABELS = ['all off', 'all stems', 'bass + drums', 'bass + vocals',
                      'bass', 'drums + vocals', 'drums', 'vocals'];
    var MIX_CODE = ['000', '111', '110', '101', '100', '011', '010', '001'];
    var STEMS = [
        { mask: 4, symbol: 'flip_bass' },
        { mask: 2, symbol: 'flip_drums' },
        { mask: 1, symbol: 'flip_vocals' }
    ];
    // MOD-UI resets a trigger widget's stored value to its 0.5 default after
    // 100 ms; spacing pulses past that avoids setPortValue ignoring a repeat.
    var PULSE_SPACING_MS = 130;

    function clampState(value) {
        var number = Math.round(Number(value));
        if (!isFinite(number)) {
            return 0;
        }
        if (number < 0) {
            return 0;
        }
        if (number > 7) {
            return 7;
        }
        return number;
    }

    function getData(event) {
        return event.data;
    }

    function wrappersFor(event) {
        var roots = [];
        if (event.icon && event.icon.length) {
            roots.push(event.icon);
        }
        if (event.settings && event.settings.length) {
            roots.push(event.settings);
        }
        return roots;
    }

    function render(event) {
        var data = getData(event);
        var state = data.stemState;
        var roots = wrappersFor(event);
        var i;

        for (i = 0; i < roots.length; i++) {
            roots[i].find('.stem-cycler-mix').each(function () {
                var button = $(this);
                var index = parseInt(button.attr('data-mix'), 10);
                var active = index === state;
                button.toggleClass('is-active', active);
                button.attr('aria-pressed', active ? 'true' : 'false');
            });
            roots[i].find('[data-role="state-badge"]').text(
                'state ' + state + ' \u00b7 ' + MIX_CODE[state] + ' \u00b7 ' + MIX_LABELS[state]
            );
            roots[i].find('.stem-cycler-stem').each(function () {
                var pill = $(this);
                var mask = parseInt(pill.attr('data-mask'), 10);
                pill.toggleClass('is-on', (MIX_BITS[state] & mask) !== 0);
            });
        }
    }

    function stepPulses(event) {
        var data = getData(event);
        var target = data.stemTarget;
        var diff;
        var i;

        data.pulseTimer = null;
        if (target === null) {
            data.pulseBusy = false;
            data.pulseState = data.stemState;
            return;
        }

        diff = MIX_BITS[data.pulseState] ^ MIX_BITS[target];
        if (diff === 0) {
            // All differing flips are sent; release the busy lock only after
            // the spacing interval so the trigger port has returned to low.
            data.pulseBusy = false;
            data.stemTarget = null;
            data.pulseState = target;
            return;
        }

        for (i = 0; i < STEMS.length; i++) {
            if (diff & STEMS[i].mask) {
                data.pulseState = stateFromBits(MIX_BITS[data.pulseState] ^ STEMS[i].mask);
                funcs.set_port_value(STEMS[i].symbol, 1);
                break;
            }
        }

        data.pulseTimer = setTimeout(function () {
            stepPulses(event);
        }, PULSE_SPACING_MS);
    }

    function stateFromBits(bits) {
        return bits === 0 ? 0 : 8 - bits;
    }

    function selectMix(event, target) {
        var data = getData(event);
        target = clampState(target);
        data.stemTarget = target;

        if (data.pulseBusy) {
            return;
        }
        data.pulseBusy = true;
        data.pulseState = data.stemState;
        stepPulses(event);
    }

    function bindRoot(event, root) {
        root.off('click.stemcycler');
        root.on('click.stemcycler', '.stem-cycler-mix', function (ev) {
            ev.preventDefault();
            ev.stopPropagation();
            selectMix(event, parseInt($(this).attr('data-mix'), 10));
        });
    }

    if (event.type === 'start') {
        var data = getData(event);
        var state = 0;
        var ports = event.ports || [];
        var i;

        for (i = 0; i < ports.length; i++) {
            if (ports[i].symbol === 'state') {
                state = clampState(ports[i].value);
                break;
            }
        }
        data.stemState = state;
        data.pulseState = state;
        data.stemTarget = null;
        data.pulseBusy = false;
        data.pulseTimer = null;

        if (event.icon && event.icon.length) {
            bindRoot(event, event.icon);
        }
        if (event.settings && event.settings.length) {
            bindRoot(event, event.settings);
        }
        render(event);
        return;
    }

    if (event.type === 'change' && event.symbol === 'state') {
        var stateData = getData(event);
        var newState = clampState(event.value);
        stateData.stemState = newState;
        if (!stateData.pulseBusy) {
            stateData.pulseState = newState;
        }
        render(event);
    }
}
