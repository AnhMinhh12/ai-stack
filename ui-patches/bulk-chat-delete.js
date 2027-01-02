(() => {
	const selected = new Set();
	// Browser sessions can authenticate exclusively with same-origin cookies.
	const authHeaders = () => {
		const token = localStorage.getItem('token');
		return token ? { Authorization: 'Bearer ' + token } : {};
	};
	let toolbar;

	const chatRows = () => {
		return [...document.querySelectorAll('#sidebar-chat-item > a[href^="/c/"]')]
			.map((link) => {
				const id = new URL(link.href, window.location.origin).pathname.split('/')[2];
				return id ? { id, link } : null;
			})
			.filter(Boolean);
	};

	const updateToolbar = () => {
		if (!toolbar) return;
		const count = selected.size;
		toolbar.style.display = count === 0 ? 'none' : 'flex';
		const countLabel = toolbar.querySelector('[data-count]');
		const deleteLabel = toolbar.querySelector('[data-delete]');
		if (countLabel.textContent !== `${count} đã chọn`) countLabel.textContent = `${count} đã chọn`;
		if (deleteLabel.textContent !== `Xóa (${count})`) deleteLabel.textContent = `Xóa (${count})`;
	};

	const setSelected = (id, checked) => {
		if (checked) selected.add(id);
		else selected.delete(id);
		updateToolbar();
	};

	const createToolbar = () => {
		if (toolbar) return;
		toolbar = document.createElement('div');
		toolbar.id = 'htmp-bulk-chat-delete';
		toolbar.innerHTML = `
			<span data-count></span>
			<button type="button" data-select-all>Chọn tất cả</button>
			<button type="button" data-clear>Bỏ chọn</button>
			<button type="button" data-delete></button>`;
		Object.assign(toolbar.style, {
			position: 'fixed',
			left: '12px',
			bottom: '12px',
			zIndex: '100000',
			display: 'flex',
			alignItems: 'center',
			gap: '8px',
			flexWrap: 'wrap',
			maxWidth: 'min(420px, calc(100vw - 24px))',
			padding: '10px 12px',
			border: '1px solid #d1d5db',
			borderRadius: '12px',
			background: 'Canvas',
			color: 'CanvasText',
			boxShadow: '0 8px 24px #0003',
			font: '13px system-ui, sans-serif',
		});
		for (const button of toolbar.querySelectorAll('button')) {
			Object.assign(button.style, {
				border: '0',
				borderRadius: '8px',
				padding: '6px 9px',
				background: 'color-mix(in srgb, CanvasText 10%, Canvas)',
				color: 'CanvasText',
				cursor: 'pointer',
			});
		}
		const deleteButton = toolbar.querySelector('[data-delete]');
		deleteButton.style.background = '#dc2626';
		deleteButton.style.color = '#fff';
		toolbar.querySelector('[data-select-all]').addEventListener('click', async (event) => {
			const button = event.currentTarget;
			button.disabled = true;
			button.textContent = 'Đang tải lịch sử…';
			try {
				const response = await fetch('/api/v1/chats/?include_pinned=true&include_folders=true', {
					headers: authHeaders(),
					credentials: 'same-origin',
				});
				if (!response.ok) throw new Error(`HTTP ${response.status}`);
				const chats = await response.json();
				for (const chat of chats) if (chat.id) selected.add(chat.id);
				scan();
			} catch (error) {
				window.alert(`Không tải được toàn bộ lịch sử: ${error.message}`);
			} finally {
				button.disabled = false;
				button.textContent = 'Chọn tất cả lịch sử';
			}
		});
		toolbar.querySelector('[data-clear]').addEventListener('click', () => {
			selected.clear();
			scan();
		});
		deleteButton.addEventListener('click', deleteSelected);
		document.body.appendChild(toolbar);
		updateToolbar();
	};

	async function deleteSelected() {
		const ids = [...selected];
		if (!ids.length) return;
		const confirmed = window.confirm(`Xóa vĩnh viễn ${ids.length} hội thoại đã chọn?`);
		if (!confirmed) return;

		const succeeded = [];
		const failed = [];
		for (let index = 0; index < ids.length; index += 8) {
			const batch = ids.slice(index, index + 8);
			const results = await Promise.all(batch.map(async (id) => {
				try {
					const response = await fetch(`/api/v1/chats/${encodeURIComponent(id)}`, {
						method: 'DELETE',
						headers: authHeaders(),
						credentials: 'same-origin',
					});
					return { id, ok: response.ok };
				} catch {
					return { id, ok: false };
				}
			}));
			for (const result of results) (result.ok ? succeeded : failed).push(result.id);
		}

		const currentId = window.location.pathname.match(/^\/c\/([^/]+)/)?.[1];
		if (failed.length) {
			window.alert(`Đã xóa ${succeeded.length}/${ids.length} hội thoại. ${failed.length} hội thoại chưa xóa được.`);
		} else {
			window.alert(`Đã xóa ${succeeded.length} hội thoại.`);
		}
		if (currentId && succeeded.includes(currentId)) window.location.assign('/');
		else window.location.reload();
	}

	// ========================================================
	// HTMP ERP - Báo cáo câu trả lời sai (Incident Reporting)
	// ========================================================
	let activeReportTarget = null;
	let reportModalEl = null;

	function getOrCreateReportModal() {
		if (reportModalEl) return reportModalEl;
		const el = document.createElement('div');
		el.id = 'htmp-incident-report-modal';
		el.style.display = 'none';
		el.innerHTML = `
			<div class="htmp-crm-backdrop" style="position:fixed;inset:0;background:rgba(0,0,0,0.55);backdrop-filter:blur(3px);z-index:999999;display:flex;align-items:center;justify-content:center;padding:16px;">
				<div class="htmp-crm-box" style="background:#ffffff;color:#182232;border:1px solid #e2e8f0;border-radius:14px;width:100%;max-width:540px;box-shadow:0 20px 40px rgba(0,0,0,0.25);overflow:hidden;font-family:system-ui,-apple-system,sans-serif;">
					<div style="display:flex;align-items:center;justify-content:space-between;padding:14px 18px;border-bottom:1px solid #e2e8f0;font-weight:700;font-size:15px;">
						<div style="display:flex;align-items:center;gap:8px;">
							<span style="font-size:17px;color:#dc2626;">🚩</span>
							<span>Báo cáo câu trả lời không chính xác</span>
						</div>
						<button type="button" data-close style="background:none;border:none;font-size:18px;cursor:pointer;color:inherit;opacity:0.6;line-height:1;padding:4px;">✕</button>
					</div>
					<div style="padding:16px 18px;display:flex;flex-direction:column;gap:12px;font-size:13px;">
						<p style="margin:0;color:#64748b;line-height:1.5;">Báo cáo của bạn sẽ được ghi nhận vào trang <strong>Theo dõi sự cố ERP</strong> cùng ảnh chụp câu hỏi và kết quả để quản trị viên đối soát, khắc phục.</p>
						<div style="background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;max-height:120px;overflow-y:auto;">
							<div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#64748b;margin-bottom:4px;">Câu hỏi của bạn:</div>
							<div data-q style="font-weight:500;white-space:pre-wrap;word-break:break-word;color:#1e293b;"></div>
						</div>
						<div>
							<label style="display:block;font-size:12px;font-weight:600;margin-bottom:5px;color:#334155;">Mô tả lỗi hoặc lý do báo cáo (tùy chọn):</label>
							<textarea data-note rows="3" placeholder="Ví dụ: Sai số lượng tồn kho, thiếu sản phẩm trong bảng, đơn giá không khớp..." style="width:100%;box-sizing:border-box;border-radius:8px;border:1px solid #cbd5e1;background:#fff;color:#182232;padding:8px 10px;font-family:inherit;font-size:13px;resize:vertical;outline:none;"></textarea>
						</div>
					</div>
					<div style="display:flex;justify-content:flex-end;gap:10px;padding:12px 18px;border-top:1px solid #e2e8f0;background:#f8fafc;">
						<button type="button" data-cancel style="border:1px solid #cbd5e1;background:#fff;color:#334155;border-radius:8px;padding:7px 14px;cursor:pointer;font-weight:500;font-size:13px;">Hủy</button>
						<button type="button" data-submit style="border:none;background:#dc2626;color:#fff;border-radius:8px;padding:7px 16px;cursor:pointer;font-weight:600;font-size:13px;">Gửi báo cáo</button>
					</div>
				</div>
			</div>
		`;

		// Adjust for dark mode
		const applyThemeToModal = () => {
			const isDark = document.documentElement.classList.contains('dark');
			const box = el.querySelector('.htmp-crm-box');
			const foot = el.querySelector('.htmp-crm-box > div:last-child');
			const preview = el.querySelector('[data-q]')?.parentElement;
			const textarea = el.querySelector('textarea');
			const cancelBtn = el.querySelector('[data-cancel]');
			if (box) {
				box.style.background = isDark ? '#1e2225' : '#ffffff';
				box.style.color = isDark ? '#edf0f2' : '#182232';
				box.style.borderColor = isDark ? '#30363a' : '#e2e8f0';
			}
			if (foot) {
				foot.style.background = isDark ? '#191c1e' : '#f8fafc';
				foot.style.borderColor = isDark ? '#30363a' : '#e2e8f0';
			}
			if (preview) {
				preview.style.background = isDark ? '#272c30' : '#f8fafc';
				preview.style.borderColor = isDark ? '#30363a' : '#e2e8f0';
			}
			if (textarea) {
				textarea.style.background = isDark ? '#191c1e' : '#fff';
				textarea.style.color = isDark ? '#edf0f2' : '#182232';
				textarea.style.borderColor = isDark ? '#40484f' : '#cbd5e1';
			}
			if (cancelBtn) {
				cancelBtn.style.background = isDark ? '#272c30' : '#fff';
				cancelBtn.style.color = isDark ? '#edf0f2' : '#334155';
				cancelBtn.style.borderColor = isDark ? '#40484f' : '#cbd5e1';
			}
		};

		el.querySelector('[data-close]').addEventListener('click', () => { el.style.display = 'none'; });
		el.querySelector('[data-cancel]').addEventListener('click', () => { el.style.display = 'none'; });
		el.querySelector('.htmp-crm-backdrop').addEventListener('click', (e) => {
			if (e.target === el.querySelector('.htmp-crm-backdrop')) el.style.display = 'none';
		});

		el.querySelector('[data-submit]').addEventListener('click', async () => {
			if (!activeReportTarget) return;
			const submitBtn = el.querySelector('[data-submit]');
			submitBtn.disabled = true;
			submitBtn.textContent = 'Đang gửi…';
			const note = el.querySelector('[data-note]').value.trim();

			try {
				const token = localStorage.getItem('token') || '';
				const response = await fetch('/openai/erp-incidents/report', {
					method: 'POST',
					headers: {
						'Content-Type': 'application/json',
						...(token ? { Authorization: 'Bearer ' + token } : {})
					},
					credentials: 'same-origin',
					body: JSON.stringify({
						chat_id: activeReportTarget.chatId,
						message_id: activeReportTarget.messageId,
						question: activeReportTarget.question,
						answer: activeReportTarget.answer,
						note: note
					})
				});

				if (!response.ok) throw new Error('HTTP ' + response.status);

				el.style.display = 'none';
				if (activeReportTarget.btn) {
					activeReportTarget.btn.disabled = true;
					activeReportTarget.btn.innerHTML = `
						<span style="color:#059669;font-weight:600;display:inline-flex;align-items:center;gap:3px;">
							<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><polyline points="20 6 9 17 4 12"/></svg>
							Đã báo cáo
						</span>
					`;
				}
				window.alert('Đã gửi báo cáo sự cố thành công! Quản trị viên sẽ kiểm tra lại.');
			} catch (err) {
				window.alert('Không thể gửi báo cáo sự cố: ' + err.message);
			} finally {
				submitBtn.disabled = false;
				submitBtn.textContent = 'Gửi báo cáo';
			}
		});

		document.body.appendChild(el);
		reportModalEl = el;
		reportModalEl._applyTheme = applyThemeToModal;
		return reportModalEl;
	}

	function openReportDialog(target) {
		activeReportTarget = target;
		const modal = getOrCreateReportModal();
		modal._applyTheme();
		modal.querySelector('[data-q]').textContent = target.question || '(Không tìm thấy nội dung câu hỏi)';
		modal.querySelector('[data-note]').value = '';
		modal.style.display = 'block';
	}

	function scanReportButtons() {
		// Tìm các nút thao tác phản hồi (copy-response-button)
		for (const copyBtn of document.querySelectorAll('.copy-response-button')) {
			const parent = copyBtn.parentElement;
			if (!parent || parent.querySelector('.htmp-report-btn')) continue;

			const reportBtn = document.createElement('button');
			reportBtn.type = 'button';
			reportBtn.className = 'htmp-report-btn p-1.5 hover:bg-black/5 dark:hover:bg-white/5 rounded-lg text-gray-400 hover:text-red-500 dark:hover:text-red-400 transition inline-flex items-center gap-1 text-xs';
			reportBtn.title = 'Báo cáo câu trả lời sai hoặc có sự cố';
			reportBtn.setAttribute('aria-label', 'Báo cáo kết quả sai');
			reportBtn.innerHTML = `
				<svg class="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
					<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"></path>
					<line x1="4" y1="22" x2="4" y2="15"></line>
				</svg>
				<span class="report-text" style="font-size:11.5px;font-weight:500;">Báo cáo</span>
			`;

			reportBtn.addEventListener('click', (e) => {
				e.stopPropagation();
				const messageItem = copyBtn.closest('[role="listitem"]') || copyBtn.closest('.chat-assistant') || copyBtn.closest('[id^="message-container"]');
				const prose = messageItem ? messageItem.querySelector('.markdown-prose') : null;
				const answerText = (prose ? prose.innerText : (messageItem ? messageItem.innerText : '')).trim();

				// Tìm câu hỏi người dùng gần nhất phía trước
				let questionText = '';
				let prev = messageItem ? messageItem.previousElementSibling : null;
				while (prev) {
					if (!prev.querySelector('.copy-response-button') && prev.innerText.trim()) {
						questionText = prev.innerText.trim();
						questionText = questionText.replace(/^markdown\s+Thu gọn\s+Sao chép\s+/i, '').trim();
						break;
					}
					prev = prev.previousElementSibling;
				}

				// Lấy Chat ID từ URL
				let chatId = '';
				const pathParts = window.location.pathname.split('/');
				if (pathParts[1] === 'c' || pathParts[1] === 's') {
					chatId = pathParts[2] || '';
				}

				// Lấy Message ID
				const infoBtn = messageItem ? messageItem.querySelector('[id^="info-"]') : null;
				const messageId = infoBtn ? infoBtn.id.replace('info-', '') : '';

				openReportDialog({
					btn: reportBtn,
					chatId: chatId,
					messageId: messageId,
					question: questionText,
					answer: answerText
				});
			});

			parent.appendChild(reportBtn);
		}
	}

	function scan() {
		if (!document.body) return;
		// The admin entry exists only in the account menu for administrators.
		// Clone its styling, but let the server enforce access to incident data.
		for (const adminLink of document.querySelectorAll('a[href="/admin"]')) {
			if (!adminLink.className.includes('h-[1.6875rem]') || !adminLink.parentElement) continue;
			if (adminLink.parentElement.querySelector('[data-htmp-erp-incidents]')) continue;
			const incidentLink = adminLink.cloneNode(true);
			incidentLink.href = '/openai/erp-incidents-page';
			incidentLink.dataset.htmpErpIncidents = 'true';
			incidentLink.setAttribute('aria-label', 'Theo dõi sự cố ERP');
			const label = incidentLink.querySelector('div.truncate');
			if (!label) continue;
			label.textContent = 'Theo dõi sự cố ERP';
			adminLink.insertAdjacentElement('afterend', incidentLink);
		}
		createToolbar();
		for (const { id, link } of chatRows()) {
			const row = link.parentElement;
			if (!row) continue;
			let checkbox = row.querySelector(':scope > [data-htmp-chat-id]');
			if (checkbox && checkbox.dataset.htmpChatId !== id) {
				checkbox.remove();
				checkbox = null;
			}
			if (!checkbox) {
				checkbox = document.createElement('input');
				checkbox.type = 'checkbox';
				checkbox.dataset.htmpChatId = id;
				checkbox.className = 'htmp-chat-history-checkbox';
				checkbox.setAttribute('aria-label', `Chọn hội thoại ${link.title || link.textContent.trim()}`);
				Object.assign(checkbox.style, {
					width: '16px',
					height: '16px',
					flex: '0 0 16px',
					margin: '0 5px 0 7px',
					accentColor: '#dc2626',
					cursor: 'pointer',
				});
				checkbox.addEventListener('click', (event) => event.stopPropagation());
				checkbox.addEventListener('change', () => setSelected(id, checkbox.checked));
				row.insertBefore(checkbox, link);
			}
			checkbox.checked = selected.has(id);
		}
		updateToolbar();
		scanReportButtons();
	}

	const start = () => {
		scan();
		new MutationObserver(scan).observe(document.body, { childList: true, subtree: true });
	};
	if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
	else start();
})();

// Generated Office documents. Keep the original link usable without JavaScript.
(() => {
	const selector = '.markdown-prose a[href*="/api/v1/files/"]';
	const uuid = /^[a-f0-9-]{36}$/i;
	async function readFile(id, content = false) {
		if (!uuid.test(id)) throw Error();
		const token = localStorage.getItem('token');
		const response = await fetch('/api/v1/files/' + id + (content ? '/content' : ''), {
			headers: token ? {Authorization: 'Bearer ' + token} : {}
		});
		if (!response.ok) throw Error();
		return content ? response.blob() : response.json();
	}
	function showSlides(panel, pages) {
		if (!Array.isArray(pages) || !pages.length || pages.length > 50 ||
			pages.some(src => typeof src !== 'string' || !src.startsWith('/9j/'))) throw Error();
		const body = document.createElement('section');
		body.innerHTML = `<nav aria-label="Danh sách slide"></nav>
			<main><img alt=""><footer><button aria-label="Trang trước">‹</button>
			<output aria-live="polite"></output><button aria-label="Trang sau">›</button>
			<button class="present">▷ Trình chiếu</button></footer></main>`;
		const nav = body.querySelector('nav'), stage = body.querySelector('main img');
		const [prev, next, present] = body.querySelectorAll('footer button');
		let current = 0;
		const thumbs = pages.map((src, i) => {
			const btn = document.createElement('button');
			btn.textContent = String(i+1);
			btn.setAttribute('aria-label', 'Slide ' + (i+1));
			const img = new Image();
			img.alt = '';
			img.loading = i < 4 ? 'eager' : 'lazy';
			img.decoding = 'async';
			img.src = 'data:image/jpeg;base64,' + src;
			btn.append(img);
			btn.onclick = () => select(i);
			nav.append(btn);
			return btn;
		});
		function select(index) {
			if (index < 0 || index >= pages.length) return;
			thumbs[current].removeAttribute('aria-current');
			current = index;
			thumbs[index].setAttribute('aria-current', 'page');
			thumbs[index].scrollIntoView({block:'nearest', inline:'nearest'});
			stage.src = thumbs[index].querySelector('img').src;
			stage.alt = 'Slide ' + (index + 1);
			body.querySelector('output').textContent = (index+1) + ' / ' + pages.length;
			prev.disabled = index === 0;
			next.disabled = index === pages.length-1;
		}
		function toggle() {
			const active = panel.classList.toggle('presenting');
			present.textContent = active ? 'Thu nhỏ' : '▷ Trình chiếu';
			select(current);
		}
		prev.onclick = () => select(current-1);
		next.onclick = stage.onclick = () => select(current+1);
		present.onclick = toggle;
		panel.onkeydown = e => {
			if (e.key === 'Escape') {
				e.preventDefault();
				if (panel.classList.contains('presenting')) toggle();
				else panel.close();
				return;
			}
			const move = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-1,ArrowDown:1,PageUp:-1,PageDown:1}[e.key];
			if (move) {
				e.preventDefault();
				e.stopPropagation();
				select(current + move);
			}
		};
		panel.querySelector('p').replaceWith(body);
		select(0);
	}
	function showWorkbook(panel, data) {
		const body = document.createElement('div');
		body.className = 'htmp-workbook';
		body.innerHTML = '<div class="sheet-tabs"></div><small></small><div class="sheet-scroll"><table></table></div>';
		const tabs = body.querySelector('.sheet-tabs');
		const table = body.querySelector('table');
		function select(index) {
			const sheet = data.sheets[index];
			table.replaceChildren();
			for (const values of sheet.rows) {
				const tr = table.insertRow();
				for (const text of values) tr.insertCell().textContent = text;
			}
			Array.from(tabs.children).forEach((tab, i) => tab.setAttribute('aria-pressed', String(i === index)));
			body.querySelector('small').textContent =
				`Xem trước ${sheet.rows.length}/${sheet.height} dòng · ${sheet.rows[0]?.length || 0}/${sheet.width} cột · ${data.sheets.length}/${data.count} trang tính. Hiện công thức gốc. Tải Excel để xem biểu đồ và định dạng đầy đủ.`;
			body.querySelector('.sheet-scroll').scrollTo(0, 0);
		}
		data.sheets.forEach((sheet, i) => {
			const tab = document.createElement('button');
			tab.textContent = sheet.title;
			tab.onclick = () => select(i);
			tabs.append(tab);
		});
		select(0);
		panel.querySelector('p').replaceWith(body);
	}
	function addOfficeControls(panel, meta, link) {
		if (!meta.version) return;
		const header = panel.querySelector('header');
		const version = document.createElement('button');
		version.className = 'office-version';
		version.textContent = 'v' + meta.version;
		version.title = 'Phiên bản ' + meta.version;
		header.querySelector('strong').after(version);
		if (uuid.test(meta.parent_id)) {
			version.textContent += ' ▾';
			version.title = 'Xem phiên bản trước';
			version.onclick = async () => {
				version.disabled = true;
				try {
					const parent = await readFile(meta.parent_id);
					if (!parent.meta || !uuid.test(parent.meta.preview_id)) throw Error();
					if (!panel.open) return;
					const back = link.cloneNode(false);
					back.href = '/api/v1/files/' + meta.parent_id + '/content';
					panel.close();
					preview(parent.meta, back);
				} catch {
					version.textContent = 'Bản trước không khả dụng';
				}
			};
		} else version.disabled = true;
		const review = document.createElement('button');
		review.textContent = 'Kiểm tra';
		review.setAttribute('aria-expanded','false');
		review.className = 'office-checks';
		version.after(review);
		const box = document.createElement('aside');
		box.className = 'office-review';
		box.hidden = true;
		panel.append(box);
		function line(text, tag = 'div') {
			const el = document.createElement(tag);
			el.textContent = text;
			box.append(el);
		}
		line('Mẫu ' + meta.theme + ' · Phiên bản ' + meta.version,'strong');
		const audit = meta.visual_review;
		if (Array.isArray(audit?.pages)) {
			line('Qwen đã xem bố cục ' + audit.checked + '/' + audit.pages.length + ' trang kết xuất.');
			const issues = audit.pages.map((message, i) => [message,i]).filter(([message]) => message !== 'Chưa thấy lỗi bố cục');
			for (const [message,i] of issues) line('Trang ' + (i+1) + ' · ' + message);
			if (!issues.length) line('Chưa thấy lỗi bố cục trên ảnh thu nhỏ.');
		} else line('Chưa đánh giá được bố cục bằng hình ảnh.');
		line(meta.metric_checks ? 'Đã kiểm tra ' + meta.metric_checks + ' liên kết hoặc điều kiện số liệu.' : 'Chưa có số liệu liên kết để đối chiếu.');
		line('Cần rà soát nội dung và dữ liệu nguồn trước khi sử dụng.', 'small');
		review.onclick = () => {
			box.hidden = !box.hidden;
			review.setAttribute('aria-expanded', String(!box.hidden));
		};
	}
	const previewCache = new Map();
	const pageUrlCache = new Map();
	function loadPreviewBlob(previewId) {
		if (!previewCache.has(previewId)) {
			const pending = readFile(previewId, true).catch(err => {
				previewCache.delete(previewId);
				throw err;
			});
			previewCache.set(previewId, pending);
		}
		return previewCache.get(previewId);
	}
	function loadPageUrl(pageId) {
		if (!pageUrlCache.has(pageId)) {
			const pending = readFile(pageId, true)
				.then(blob => URL.createObjectURL(blob))
				.catch(err => {
					pageUrlCache.delete(pageId);
					throw err;
				});
			pageUrlCache.set(pageId, pending);
		}
		return pageUrlCache.get(pageId);
	}
	function showWebpSlides(panel, pageIds, previewId) {
		if (!Array.isArray(pageIds) || !pageIds.length || pageIds.length > 50 ||
			pageIds.some(id => !uuid.test(id))) throw Error();
		const body = document.createElement('section');
		body.innerHTML = `<nav aria-label="Danh sách slide"></nav>
			<main><img alt=""><footer><button aria-label="Trang trước">‹</button>
			<output aria-live="polite"></output><button aria-label="Trang sau">›</button>
			<button class="present">▷ Trình chiếu</button></footer></main>`;
		const nav = body.querySelector('nav'), stage = body.querySelector('main img');
		const [prev, next, present] = body.querySelectorAll('footer button');
		let current = 0;
		const thumbs = pageIds.map((id, i) => {
			const btn = document.createElement('button');
			btn.textContent = String(i+1);
			btn.setAttribute('aria-label', 'Slide ' + (i+1));
			const img = new Image();
			img.alt = '';
			img.decoding = 'async';
			btn.append(img);
			btn.onclick = () => select(i);
			nav.append(btn);
			return btn;
		});
		let seq = 0;
		function select(index) {
			if (index < 0 || index >= pageIds.length) return;
			thumbs[current].removeAttribute('aria-current');
			current = index;
			thumbs[index].setAttribute('aria-current', 'page');
			thumbs[index].scrollIntoView({block:'nearest', inline:'nearest'});
			body.querySelector('output').textContent = (index+1) + ' / ' + pageIds.length;
			prev.disabled = index === 0;
			next.disabled = index === pageIds.length-1;
			const reqSeq = ++seq;
			loadPageUrl(pageIds[index]).then(objUrl => {
				if (!panel.open || reqSeq !== seq) return;
				stage.src = objUrl;
				stage.alt = 'Slide ' + (index + 1);
			}).catch(() => {});
			if (index + 1 < pageIds.length) loadPageUrl(pageIds[index + 1]).catch(() => {});
			if (index - 1 >= 0) loadPageUrl(pageIds[index - 1]).catch(() => {});
		}
		function toggle() {
			const active = panel.classList.toggle('presenting');
			present.textContent = active ? 'Thu nhỏ' : '▷ Trình chiếu';
			select(current);
		}
		prev.onclick = () => select(current-1);
		next.onclick = stage.onclick = () => select(current+1);
		present.onclick = toggle;
		panel.onkeydown = e => {
			if (e.key === 'Escape') {
				e.preventDefault();
				if (panel.classList.contains('presenting')) toggle();
				else panel.close();
				return;
			}
			const move = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-1,ArrowDown:1,PageUp:-1,PageDown:1}[e.key];
			if (move) {
				e.preventDefault();
				e.stopPropagation();
				select(current + move);
			}
		};
		panel.querySelector('p').replaceWith(body);
		select(0);
		if (uuid.test(previewId)) {
			loadPreviewBlob(previewId)
				.then(blob => blob.text())
				.then(text => {
					if (!panel.open) return;
					const manifest = JSON.parse(text);
					const list = Array.isArray(manifest?.thumbs) ? manifest.thumbs : [];
					list.forEach((b64, i) => {
						if (thumbs[i] && typeof b64 === 'string' && b64.startsWith('UklGR')) {
							thumbs[i].querySelector('img').src = 'data:image/webp;base64,' + b64;
						}
					});
				})
				.catch(() => {});
		}
	}
	async function preview(meta, link) {
		const panel = document.createElement('dialog');
		panel.className = 'htmp-deck';
		panel.innerHTML = '<header><strong></strong><a>Tải PPTX</a><button aria-label="Đóng">✕</button></header><p>Đang mở bản xem trước…</p>';
		panel.querySelector('strong').textContent = meta.name;
		panel.querySelector('a').href = link.href;
		panel.querySelector('a').textContent = 'Tải ' + link.dataset.ext;
		panel.querySelector('button').onclick = () => panel.close();
		addOfficeControls(panel, meta, link);
		document.body.append(panel);
		let url;
		panel.onclose = () => {
			if (url) URL.revokeObjectURL(url);
			panel.remove();
		};
		panel.showModal();
		panel.onkeydown = e => { if (e.key === 'Escape') panel.close(); };
		try {
			if (meta.preview_format === 'webp_pages' && Array.isArray(meta.preview_pages) && meta.preview_pages.length) {
				showWebpSlides(panel, meta.preview_pages, meta.preview_id);
				return;
			}
			const blob = await loadPreviewBlob(meta.preview_id);
			if (!panel.open) return;
			if (meta.preview_format === 'workbook') {
				const workbook = JSON.parse(await blob.text());
				if (panel.open) showWorkbook(panel, workbook);
				return;
			}
			if (meta.preview_format === 'json') {
				const pages = JSON.parse(await blob.text());
				if (panel.open) showSlides(panel, pages);
				return;
			}
			if (await blob.slice(0,4).text() !== '%PDF') throw Error();
			const frame = document.createElement('iframe');
			frame.title = meta.name;
			url = URL.createObjectURL(new Blob([blob], {type:'application/pdf'}));
			frame.src = url + '#pagemode=thumbs&view=Fit';
			panel.querySelector('p').replaceWith(frame);
		} catch {
			panel.querySelector('p').textContent = 'Không mở được bản xem trước. Bạn có thể tải tệp ở trên.';
		}
	}
	async function enhance(link) {
		const match = link.pathname.match(/^\/api\/v1\/files\/([a-f0-9-]{36})\/content$/i);
		if (!match || link.origin !== location.origin || link.dataset.checkedFile === match[1]) return;
		link.dataset.checkedFile = match[1];
		try {
			const {meta} = await readFile(match[1]);
			if (!link.isConnected || meta?.generated_by !== 'qwen_chat' || !/\.(pptx|xlsx|docx)$/i.test(meta.name)) return;
			link.classList.add('htmp-office');
			link.dataset.ext = meta.name.split('.').pop().toUpperCase();
			if (uuid.test(meta.preview_id)) {
				const button = document.createElement('button');
				button.className = 'htmp-view';
				button.textContent = meta.slide_count ? 'Xem trước · ' + meta.slide_count + ' slide' : 'Xem trước';
				if (meta.version) button.textContent += ' · v' + meta.version;
				button.onmouseenter = button.onfocus = () => {
					if (meta.preview_format === 'webp_pages' && Array.isArray(meta.preview_pages) && meta.preview_pages.length) {
						loadPageUrl(meta.preview_pages[0]).catch(() => {});
					}
					loadPreviewBlob(meta.preview_id).catch(() => {});
				};
				button.onclick = () => preview(meta, link);
				link.after(button);
			}
		} catch { /* Preserve ordinary links on shared or expired sessions. */ }
	}
	const scan = () => document.querySelectorAll(selector).forEach(enhance);
	let timer;
	new MutationObserver(() => {
		clearTimeout(timer);
		timer = setTimeout(scan, 300);
	}).observe(document.body, {childList:true, subtree:true});
	scan();
})();

// Temporary Qwen spreadsheets. Open WebUI 0.14.3 otherwise decodes XLSX as UTF-8.
// Keep original bytes in this tab only, bounded by time, count and per-file size.
(() => {
	const files = new Set();
	const remember = (list) => {
		for (const file of list || []) {
			if (!/\.xlsx$/i.test(file.name) || file.size > 15 * 1024 * 1024) continue;
			if (files.size >= 10) files.delete(files.values().next().value);
			files.add(file);
			setTimeout(() => files.delete(file), 10 * 60 * 1000);
		}
	};
	document.addEventListener('change', e => {
		if (e.target.matches?.('input[type=file][multiple]') && document.getElementById('chat-input')) {
			remember(e.target.files);
		}
	}, true);
	document.addEventListener('drop', e => {
		if (document.getElementById('chat-input')) remember(e.dataTransfer?.files);
	}, true);
	window.addEventListener('pagehide', () => files.clear());
	const send = window.fetch.bind(window);
	window.fetch = async (url, init) => {
		if (!files.size || typeof init?.body !== 'string' || init.method !== 'POST') return send(url, init);
		const endpoint = new URL(url.url || url, location.href);
		if (endpoint.origin !== location.origin || endpoint.pathname !== '/api/chat/completions') return send(url, init);
		let body;
		try { body = JSON.parse(init.body); } catch { return send(url, init); }
		if (body?.model !== 'qwen4-35b-a3b' || !body.chat_id?.startsWith('temporary') ||
			!Array.isArray(body.files)) return send(url, init);
		let changed = false;
		for (const item of body.files) {
			if (item.type !== 'text' || !/\.xlsx$/i.test(item.name) || !item.content?.startsWith('PK')) continue;
			const candidates = [...files].filter(file => file.name === item.name && file.size === item.size);
			if (candidates.length !== 1 || (await candidates[0].text()) !== item.content) continue;
			const encoded = await new Promise((resolve, reject) => {
				const reader = new FileReader();
				reader.onload = () => resolve(reader.result.split(',')[1]);
				reader.onerror = () => reject(reader.error);
				reader.readAsDataURL(candidates[0]);
			});
			item.content = 'data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,' + encoded;
			changed = true;
		}
		return send(url, changed ? {...init, body: JSON.stringify(body)} : init);
	};
})();
