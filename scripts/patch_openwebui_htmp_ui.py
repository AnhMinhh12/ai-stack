#!/usr/bin/env python3
"""Apply HTMP UI customizations to Open WebUI frontend source before `npm run build`.

Replaces legacy compiled-asset bind mounts (`ui-patches/index.html`, `2.Czbv28Xq.js`,
`Cskhiuvj.js`, `D5GoHi-U.js`, `DoNOBSZH.js`) so every source build produces consistent
SvelteKit bundle hashes with zero 404 asset mismatches.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

VI_TRANSLATIONS: dict[str, str] = {
    "Choose the color theme used by the interface.": "Chọn chủ đề màu sắc cho giao diện.",
    "Choose the language used for interface text.": "Chọn ngôn ngữ hiển thị giao diện.",
    "Set the default system prompt for new chats.": "Đặt prompt hệ thống mặc định cho các đoạn chat mới.",
    "Model parameters": "Tham số mô hình",
    "Model Parameters": "Tham số mô hình",
    "Show or hide custom generation parameters.": "Hiển thị hoặc ẩn các tham số sinh phản hồi tùy chỉnh.",
    "Enter system prompt here": "Nhập prompt hệ thống tại đây",
    "Select a theme": "Chọn một chủ đề",
    "Select a language": "Chọn một ngôn ngữ",
    "Personal": "Cá nhân",
    "Basics": "Cơ bản",
    "Preferences": "Tùy chọn",
    "Keyboard": "Bàn phím",
    "Services": "Dịch vụ",
    "Data": "Dữ liệu",
    "Data Controls": "Kiểm soát dữ liệu",
    "Usage": "Mức sử dụng",
    "Profile": "Hồ sơ",
    "System": "Hệ thống",
    "General": "Cài đặt chung",
    "Interface": "Giao diện",
    "Audio": "Âm thanh",
    "Account": "Tài khoản",
    "About": "Giới thiệu",
    "Search": "Tìm kiếm",
    "Back": "Quay lại",
    "Notification": "Thông báo",
    "Notifications": "Thông báo",
    "Shortcuts": "Phím tắt",
    "Connections": "Kết nối",
    "Integrations": "Tích hợp",
    "Personalization": "Cá nhân hóa",
    "Archived Chats": "Lưu các cuộc Chat",
    "Save": "Lưu",
    "Cancel": "Hủy",
    "Close": "Đóng",
    "Tools": "Công cụ",
    "Quality": "Chất lượng",
    "Experience": "Trải nghiệm",
    "Choose a dedicated model for context compaction summaries. Current Model follows the active chat model.": (
        "Chọn mô hình chuyên dụng để tóm tắt nén ngữ cảnh. Mô hình hiện tại sẽ theo mô hình chat đang hoạt động."
    ),
    "Choose the browser voice used for speech output.": "Chọn giọng đọc trình duyệt cho đầu ra âm thanh.",
    "Choose the configured text-to-speech service voice.": (
        "Chọn giọng đọc của dịch vụ chuyển văn bản thành giọng nói đã cấu hình."
    ),
    "Choose the engine used to read assistant responses aloud.": (
        "Chọn công cụ để đọc to phản hồi của trợ lý."
    ),
    "Choose the engine used to transcribe voice input.": (
        "Chọn công cụ để chuyển đổi giọng nói đầu vào thành văn bản."
    ),
    "Choose the gender value stored on your profile.": "Chọn giới tính lưu trong hồ sơ của bạn.",
    "Choose whether Enter sends immediately or uses Ctrl+Enter.": (
        "Chọn gửi tin nhắn bằng phím Enter hoặc dùng tổ hợp Ctrl+Enter."
    ),
    "Choose whether the app opens to the default home or chat view.": (
        "Chọn mở ứng dụng ở chế độ trang chủ mặc định hay khung chat."
    ),
    "Chat Direction": "Hướng văn bản",
    "Landing Page": "Trang khởi đầu",
    "Chat Background Image": "Hình nền trò chuyện",
    "User Location": "Vị trí người dùng",
    "Text-to-Speech Engine": "Công cụ chuyển văn bản thành giọng nói",
    "Speech-to-Text Engine": "Công cụ chuyển giọng nói thành văn bản",
    "Change Password": "Đổi mật khẩu",
    "Current Password": "Mật khẩu hiện tại",
    "New Password": "Mật khẩu mới",
    "Confirm Password": "Xác nhận mật khẩu",
    "Enter your current password": "Nhập mật khẩu hiện tại",
    "Enter your new password": "Nhập mật khẩu mới",
    "Confirm your new password": "Xác nhận mật khẩu mới",
    "Update password": "Cập nhật mật khẩu",
    "Update the password used for email and password sign-in.": (
        "Cập nhật mật khẩu dùng để đăng nhập bằng mã nhân viên và mật khẩu."
    ),
    "Set the display name shown across your account.": "Đặt tên hiển thị dùng trên toàn bộ tài khoản.",
    "Enter your name": "Nhập họ và tên",
    "Add optional profile context visible where profiles are shown.": (
        "Thêm thông tin tiểu sử hiển thị trên hồ sơ."
    ),
    "Share your background and interests": "Chia sẻ thông tin giới thiệu và sở thích",
    "Set the birth date saved with your profile.": "Cài đặt ngày sinh lưu trong hồ sơ của bạn.",
    "Show or hide sensitive account secrets.": "Hiển thị hoặc ẩn thông tin bảo mật tài khoản.",
    "Copy the current session token for authenticated requests.": (
        "Sao chép mã phiên làm việc hiện tại để xác thực."
    ),
    "Create, copy, or rotate your API key.": "Tạo, sao chép hoặc xoay vòng khóa API của bạn.",
    "Copy API Key": "Sao chép Khóa API",
    "Create new secret key": "Tạo khóa bí mật mới",
    "Create new key": "Tạo khóa mới",
    "Delete API Key?": "Xóa Khóa API?",
    "This will revoke the current API key.": "Thao tác này sẽ thu hồi khóa API hiện tại.",
    "Check for updates": "Kiểm tra cập nhật",
    "See what's new": "Xem điểm mới",
    "View the installed version and check release updates.": (
        "Xem phiên bản hiện tại và kiểm tra bản cập nhật."
    ),
    "Delete Account": "Xóa tài khoản",
    "Import Chats": "Nhập cuộc trò chuyện",
    "Export Chats": "Xuất cuộc trò chuyện",
    "Memory": "Bộ nhớ",
    "Manage Memory": "Quản lý bộ nhớ",
    "Clear Memory": "Xóa bộ nhớ",
    "Voice": "Giọng nói",
    "Auto-playback response": "Tự động phát lại phản hồi",
    "Auto-copy response to clipboard": "Tự động sao chép phản hồi vào clipboard",
    "Collapse code blocks by default": "Mặc định thu gọn khối mã",
    "Display emoji in call": "Hiển thị biểu tượng cảm xúc trong cuộc gọi",
    "Widescreen Mode": "Chế độ màn hình rộng",
}

HEAD_INJECT_HTML = r"""
	<script src="/static/bulk-chat-delete.js?v=erp-report-button-2" defer crossorigin="use-credentials"></script>
	<script>
		(() => {
			const dict = {
				'Personal': 'Cá nhân',
				'Basics': 'Cơ bản',
				'Preferences': 'Tùy chọn',
				'Keyboard': 'Bàn phím',
				'Services': 'Dịch vụ',
				'Data': 'Dữ liệu',
				'Data Controls': 'Kiểm soát dữ liệu',
				'Usage': 'Mức sử dụng',
				'Profile': 'Hồ sơ',
				'System': 'Hệ thống'
			};
			const translateTextNodes = (root) => {
				if (!root) return;
				const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null, false);
				let node;
				while ((node = walker.nextNode())) {
					const trimmed = node.nodeValue?.trim();
					if (!trimmed) continue;
					if (dict[trimmed]) {
						node.nodeValue = node.nodeValue.replace(trimmed, dict[trimmed]);
					} else if (trimmed.includes('View Result from ask_erp')) {
						node.nodeValue = node.nodeValue.replace(/View Result from ask_erp/g, 'Đã truy xuất CSDL ERP (ask_erp)');
					} else if (trimmed.startsWith('View Result from')) {
						node.nodeValue = node.nodeValue.replace(/View Result from/g, 'Xem kết quả từ');
					} else if (trimmed.includes('Executing ask_erp...')) {
						node.nodeValue = node.nodeValue.replace(/Executing ask_erp\.\.\./g, 'Đang truy xuất CSDL ERP HTMP...');
					} else if (trimmed.startsWith('Executing')) {
						node.nodeValue = node.nodeValue.replace(/Executing/g, 'Đang thực thi');
					} else if (trimmed.includes('Preparing ask_erp...')) {
						node.nodeValue = node.nodeValue.replace(/Preparing ask_erp\.\.\./g, 'Chuẩn bị tra cứu ERP...');
					} else if (trimmed.startsWith('Preparing')) {
						node.nodeValue = node.nodeValue.replace(/Preparing/g, 'Đang chuẩn bị');
					}
				}
			};
			const fixInputsAndTranslate = () => {
				document.querySelectorAll('input[type="email"]').forEach((el) => {
					el.type = 'text';
					el.setAttribute('autocomplete', 'username');
					if (!el.dataset.patched) {
						el.dataset.patched = '1';
						if (el.placeholder && /email/i.test(el.placeholder)) {
							el.placeholder = 'Nhập mã nhân viên (VD: HP0001)';
						}
					}
				});
				document.querySelectorAll('form').forEach((form) => {
					form.setAttribute('novalidate', 'true');
				});
				translateTextNodes(document.body || document.documentElement);
			};
			if (document.readyState === 'loading') {
				document.addEventListener('DOMContentLoaded', fixInputsAndTranslate);
			} else {
				fixInputsAndTranslate();
			}
			new MutationObserver(fixInputsAndTranslate).observe(document.documentElement, { childList: true, subtree: true });
		})();
	</script>
	<style>
		/* HTMP ERP - ChatGPT-style Thinking & Table Layout Polish */
		div.text-\[0\.9375rem\].leading-relaxed:has(> span.animate-pulse) {
			display: inline-flex !important;
			align-items: center !important;
			gap: 8px !important;
			min-height: 28px !important;
			margin-top: 6px !important;
			margin-bottom: 4px !important;
			padding: 4px 10px 4px 0 !important;
			color: #64748b !important;
			font-size: 13.5px !important;
			font-weight: 500 !important;
			user-select: none !important;
			letter-spacing: -0.01em !important;
		}
		html.dark div.text-\[0\.9375rem\].leading-relaxed:has(> span.animate-pulse) { color: #94a3b8 !important; }
		div.text-\[0\.9375rem\].leading-relaxed:has(> span.animate-pulse)::before {
			content: "Đang suy nghĩ" !important;
			font-weight: 500 !important;
			font-size: 13.5px !important;
			background: linear-gradient(90deg, #475569 0%, #94a3b8 50%, #475569 100%) !important;
			background-size: 200% 100% !important;
			-webkit-background-clip: text !important;
			-webkit-text-fill-color: transparent !important;
			animation: htmpThinkingShimmer 2.2s ease-in-out infinite !important;
		}
		html.dark div.text-\[0\.9375rem\].leading-relaxed:has(> span.animate-pulse)::before {
			background: linear-gradient(90deg, #94a3b8 0%, #f1f5f9 50%, #94a3b8 100%) !important;
			background-size: 200% 100% !important;
			-webkit-background-clip: text !important;
			-webkit-text-fill-color: transparent !important;
		}
		div.text-\[0\.9375rem\].leading-relaxed > span.animate-pulse {
			display: inline-block !important;
			width: 6.5px !important;
			height: 6.5px !important;
			border-radius: 50% !important;
			background-color: #2563eb !important;
			box-shadow: 0 0 8px rgba(37, 99, 235, 0.6) !important;
			margin-left: 2px !important;
			vertical-align: middle !important;
			animation: htmpThinkingPulse 1.3s infinite ease-in-out !important;
		}
		html.dark div.text-\[0\.9375rem\].leading-relaxed > span.animate-pulse {
			background-color: #60a5fa !important;
			box-shadow: 0 0 10px rgba(96, 165, 250, 0.7) !important;
		}
		#response-content-container:has(.markdown-prose p, .markdown-prose table, .markdown-prose ul, .markdown-prose ol, .markdown-prose pre, .markdown-prose blockquote, .markdown-prose h1, .markdown-prose h2, .markdown-prose h3) div.text-\[0\.9375rem\].leading-relaxed:has(> span.animate-pulse)::before {
			display: none !important;
		}
		#response-content-container:has(.markdown-prose p, .markdown-prose table, .markdown-prose ul, .markdown-prose ol, .markdown-prose pre, .markdown-prose blockquote, .markdown-prose h1, .markdown-prose h2, .markdown-prose h3) div.text-\[0\.9375rem\].leading-relaxed {
			margin-top: 0 !important;
			min-height: 0 !important;
			padding: 0 !important;
		}
		#response-content-container:has(.markdown-prose p, .markdown-prose table, .markdown-prose ul, .markdown-prose ol, .markdown-prose pre, .markdown-prose blockquote, .markdown-prose h1, .markdown-prose h2, .markdown-prose h3) div.text-\[0\.9375rem\].leading-relaxed > span.animate-pulse {
			width: 2px !important;
			height: 14px !important;
			border-radius: 1px !important;
			background-color: currentColor !important;
			box-shadow: none !important;
			animation: pulse 1s cubic-bezier(0.4, 0, 0.6, 1) infinite !important;
		}
		@keyframes htmpThinkingShimmer { 0% { background-position: 100% 0; } 100% { background-position: -100% 0; } }
		@keyframes htmpThinkingPulse { 0%, 100% { transform: scale(0.85); opacity: 0.45; } 50% { transform: scale(1.3); opacity: 1; } }
		.markdown-prose div:has(> table), .markdown-prose .overflow-x-auto, .scrollbar-hidden {
			overflow-x: auto !important; max-width: 100% !important; scrollbar-width: thin !important;
			-webkit-overflow-scrolling: touch !important; border-radius: 8px !important; margin-bottom: 12px !important;
		}
		.markdown-prose table {
			width: max-content !important; min-width: 100% !important; max-width: none !important;
			border-collapse: separate !important; border-spacing: 0 !important;
			border: 1px solid #e2e8f0 !important; border-radius: 8px !important;
			margin: 8px 0 14px 0 !important; font-variant-numeric: tabular-nums !important;
			box-shadow: 0 1px 3px rgba(0, 0, 0, 0.04) !important;
		}
		html.dark .markdown-prose table {
			border: 1px solid rgba(255, 255, 255, 0.12) !important;
			background: rgba(255, 255, 255, 0.02) !important;
		}
		.markdown-prose th {
			white-space: nowrap !important; vertical-align: middle !important; text-align: center !important;
			padding: 10px 16px !important; font-size: 12px !important; font-weight: 600 !important;
			color: #334155 !important; background-color: #f8fafc !important;
			border-bottom: 2px solid #cbd5e1 !important; border-right: 1px solid #e2e8f0 !important;
		}
		html.dark .markdown-prose th {
			color: #f1f5f9 !important; background-color: rgba(255, 255, 255, 0.07) !important;
			border-bottom: 2px solid rgba(255, 255, 255, 0.16) !important; border-right: 1px solid rgba(255, 255, 255, 0.08) !important;
		}
		.markdown-prose td {
			padding: 9px 14px !important; vertical-align: middle !important; white-space: nowrap !important;
			font-size: 12.5px !important; border-bottom: 1px solid #f1f5f9 !important;
			border-right: 1px solid rgba(241, 245, 249, 0.8) !important; color: #1e293b !important;
		}
		html.dark .markdown-prose td {
			color: #e2e8f0 !important; border-bottom: 1px solid rgba(255, 255, 255, 0.05) !important;
			border-right: 1px solid rgba(255, 255, 255, 0.04) !important;
		}
		.htmp-table-export { display: inline-flex !important; gap: 8px !important; margin: 8px 0 10px 0 !important; align-items: center !important; }
		.htmp-table-export button {
			display: inline-flex !important; align-items: center !important; gap: 6px !important;
			padding: 5px 13px !important; border-radius: 6px !important; font-size: 12px !important;
			font-weight: 500 !important; border: 1px solid #cbd5e1 !important; background: #ffffff !important;
			color: #334155 !important; cursor: pointer !important;
		}
		html.dark .htmp-table-export button {
			background: rgba(255, 255, 255, 0.06) !important; border-color: rgba(255, 255, 255, 0.14) !important; color: #e2e8f0 !important;
		}
		div[role="status"][aria-live="polite"] { display: none !important; }
	</style>
	<script>
		function resizeIframe(obj) {
			try { obj.style.height = obj.contentWindow.document.documentElement.scrollHeight + 'px'; } catch (e) {}
		}
		(() => {
			const iframeThemes = new WeakMap();
			document.addEventListener('load', (event) => {
				if (event.target instanceof HTMLIFrameElement && event.target.contentWindow) {
					iframeThemes.delete(event.target.contentWindow);
				}
			}, true);
			window.addEventListener('message', (e) => {
				if (e.data && e.data.type === 'iframe:height' && e.data.height) {
					for (const iframe of document.querySelectorAll('iframe')) {
						if (iframe.contentWindow === e.source) {
							iframe.style.height = e.data.height + 'px';
							break;
						}
					}
				}
				if (e.data && (e.data.type === 'iframe:height' || e.data.themeRequest || e.data.type === 'erp:init')) {
					const isDark = document.documentElement.classList.contains('dark') || !document.documentElement.classList.contains('light');
					const theme = isDark ? 'dark' : 'light';
					if (e.source && e.source.postMessage && iframeThemes.get(e.source) !== theme) {
						try {
							iframeThemes.set(e.source, theme);
							e.source.postMessage({ type: 'erp:theme', theme }, '*');
						} catch (err) {}
					}
				}
			});
			if (window.MutationObserver) {
				new MutationObserver(() => {
					const isDark = document.documentElement.classList.contains('dark') || !document.documentElement.classList.contains('light');
					document.querySelectorAll('iframe').forEach((iframe) => {
						try {
							if (iframe.contentWindow) {
								iframeThemes.set(iframe.contentWindow, isDark ? 'dark' : 'light');
								iframe.contentWindow.postMessage({ type: 'erp:theme', theme: isDark ? 'dark' : 'light' }, '*');
							}
						} catch (err) {}
					});
				}).observe(document.documentElement, { attributes: true, attributeFilter: ['class'] });
			}
		})();
	</script>
"""


def patch_app_html(root: Path) -> None:
    app_html = root / "src" / "app.html"
    text = app_html.read_text(encoding="utf-8")
    if "bulk-chat-delete.js" not in text:
        anchor = '<script src="/static/loader.js" defer crossorigin="use-credentials"></script>'
        if anchor not in text:
            raise SystemExit("loader.js anchor not found in src/app.html")
        text = text.replace(anchor, anchor + HEAD_INJECT_HTML, 1)
    text = text.replace("<title>Open WebUI</title>", "<title>HTMP AI Chat</title>")
    app_html.write_text(text, encoding="utf-8")


def patch_vi_locale(root: Path) -> None:
    locale_path = root / "src" / "lib" / "i18n" / "locales" / "vi-VN" / "translation.json"
    if not locale_path.is_file():
        raise SystemExit(f"Locale file not found: {locale_path}")
    data = json.loads(locale_path.read_text(encoding="utf-8"))
    data.update(VI_TRANSLATIONS)
    locale_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def patch_chat_events(root: Path) -> None:
    chat_path = root / "src" / "lib" / "components" / "chat" / "Chat.svelte"
    text = chat_path.read_text(encoding="utf-8")
    if "htmp-chat-finish" not in text:
        text, n_fin = re.subn(
            r"(eventTarget\.dispatchEvent\(\s*new CustomEvent\('chat:finish'[^)]*\)\s*\)\s*;?)",
            r"\1\n\t\twindow.dispatchEvent(new Event('htmp-chat-finish'));",
            text,
            count=1,
        )
        if n_fin != 1:
            raise SystemExit(f"Expected 1 chat:finish dispatch in Chat.svelte, found {n_fin}")
    if "htmp-chat-start" not in text:
        text, n_start = re.subn(
            r"(eventTarget\.dispatchEvent\(\s*new CustomEvent\('chat:start'[^)]*\)\s*\)\s*;?)",
            r"\1\n\t\twindow.dispatchEvent(new Event('htmp-chat-start'));",
            text,
            count=1,
        )
        if n_start != 1:
            raise SystemExit(f"Expected 1 chat:start dispatch in Chat.svelte, found {n_start}")
    chat_path.write_text(text, encoding="utf-8")


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    patch_app_html(root)
    patch_vi_locale(root)
    patch_chat_events(root)
    print("Applied HTMP UI source patches cleanly.")


if __name__ == "__main__":
    main()
