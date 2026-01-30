SKILL_NAME := codex-monitor
INSTALL_DIR := $(HOME)/.clawdbot/skills/$(SKILL_NAME)

.PHONY: install uninstall

install:
	@echo "Installing $(SKILL_NAME) to $(INSTALL_DIR)..."
	@mkdir -p $(INSTALL_DIR)/scripts
	@cp SKILL.md $(INSTALL_DIR)/
	@cp scripts/sessions.py $(INSTALL_DIR)/scripts/
	@chmod +x $(INSTALL_DIR)/scripts/sessions.py
	@echo "Done. Skill installed to $(INSTALL_DIR)"

uninstall:
	@echo "Removing $(SKILL_NAME) from $(INSTALL_DIR)..."
	@rm -rf $(INSTALL_DIR)
	@echo "Done."
