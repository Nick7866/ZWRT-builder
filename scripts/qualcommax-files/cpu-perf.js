/* SPDX-License-Identifier: MIT
 *
 * RAX3000Q CPU Performance page, restyled after ZWRT's luci-app-cpufreq view.
 * Keeps luci-app-cpu-perf's UCI schema and rpcd backend, exposes only the
 * useful scaling governor / min freq / max freq controls, and drops the
 * unused optional tunables and retired governor policy sections.
 */

'use strict';
'require form';
'require rpc';
'require uci';
'require ui';
'require view';

return view.extend({
	callCpuPerf: rpc.declare({
		object: 'luci.cpu-perf',
		method: 'getCpuPerf',
		expect: { '': {} }
	}),

	callInitAction: rpc.declare({
		object: 'luci',
		method: 'setInitAction',
		params: [ 'name', 'action' ],
		expect: { result: false }
	}),

	freqFormat(freq) {
		if (!freq)
			return '-';
		return (freq >= 1000000)
			? (freq / 1000000) + ' ' + _('GHz')
			: (freq / 1000) + ' ' + _('MHz');
	},

	handleServiceAction(action) {
		return this.callInitAction('cpu-perf', action).then(success => {
			if (!success)
				throw _('Command failed');
			return true;
		}).catch(e => {
			ui.addNotification(null,
				E('p', _('Service action failed "%s %s": %s').format('cpu-perf', action, e)),
				'warning'
			);
			return false;
		});
	},

	serviceRestart() {
		return this.handleServiceAction('restart');
	},

	load() {
		return Promise.all([
			uci.load('cpu-perf'),
			this.callCpuPerf()
		]).catch(e => {
			ui.addNotification(null,
				E('p', _('An error has occurred') + ': %s'.format(e.message)),
				'warning'
			);
			return null;
		});
	},

	render(data) {
		if (!data)
			return;

		let perf = data[1] || {};
		let policies = perf.freqPolicies || {};
		let entries = [];

		for (let section of uci.sections('cpu-perf', 'cpu_freq_policy') || []) {
			let match = /^policy(\d+)$/.exec(section['.name'] || '');
			if (!match)
				continue;
			let index = match[1];
			let policy = policies[index];
			if (!policy)
				continue;
			let cpus = Array.isArray(policy.cpu) ? policy.cpu : [];
			entries.push({
				index: index,
				sectionName: section['.name'],
				policy: policy,
				cpus: cpus
			});
		}
		entries.sort((a, b) => Number(a.index) - Number(b.index));

		let m = new form.Map('cpu-perf', _('CPU Freq Settings'),
			_('Set CPU Scaling Governor to Max Performance or Balance Mode'));

		if (entries.length === 0) {
			let s = m.section(form.NamedSection, 'config', 'main');
			s.render = () => {
				this.handleSaveApply = null;
				this.handleSave = null;
				this.handleReset = null;

				return E('div', { 'class': 'cbi-section warning' }, [
					E('h3', {}, _('Unsupported device!')),
					E('p', {}, _('Your device/kernel does not support CPU frequency scaling.'))
				]);
			};
			return m.render();
		}

		for (let entry of entries) {
			let policy = entry.policy;
			let tab = String(entry.index);
			let s = m.section(form.NamedSection, entry.sectionName, 'cpu_freq_policy');
			s.tab(tab, entry.sectionName,
				_('<h4>Apply for CPU %s.</h4>').format(entry.cpus.join(' ')));

			let governors = Array.isArray(policy.sAvailGovernors) ? policy.sAvailGovernors : [];
			if (governors.length === 0 && policy.governor)
				governors = [ policy.governor ];

			let freqs = Array.isArray(policy.sAvailFreqs) ? policy.sAvailFreqs : [];
			if (freqs.length === 0) {
				freqs = [ policy.minFreq, policy.maxFreq ].filter(f => f);
			}

			let o = s.taboption(tab, form.ListValue,
				'scaling_governor', _('CPU Scaling Governor'));
			o.rmempty = false;
			for (let governor of governors)
				o.value(governor);

			o = s.taboption(tab, form.ListValue,
				'scaling_min_freq', _('Min Idle CPU Freq'));
			o.rmempty = false;
			for (let freq of freqs)
				o.value(String(freq), this.freqFormat(Number(freq)));

			o = s.taboption(tab, form.ListValue,
				'scaling_max_freq', _('Max Turbo Boost CPU Freq'));
			o.rmempty = false;
			for (let freq of freqs)
				o.value(String(freq), this.freqFormat(Number(freq)));
			o.validate = function(section_id, value) {
				if (!section_id)
					return true;
				else if (value === null || value === '')
					return _('Expecting: %s').format(_('non-empty value'));

				let minOptions = this.map.lookupOption('scaling_min_freq', section_id);
				let minfreq = (minOptions && minOptions[0])
					? minOptions[0].formvalue(section_id)
					: null;
				if (minfreq && parseInt(value) < parseInt(minfreq))
					return _('Max CPU Freq cannot be lower than Min CPU Freq.');

				return true;
			};
		}

		return m.render();
	},

	handleSaveApply(ev, mode) {
		return this.handleSave(ev).then(() => {
			ui.changes.apply(mode == '0');
			window.setTimeout(() => this.serviceRestart(), 3000);
		});
	}
});
