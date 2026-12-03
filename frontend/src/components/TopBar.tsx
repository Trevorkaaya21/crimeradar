// The top right corner: Report (a crime that just happened), Help (always one tap away) and You (places and settings).
// This is the only Help button. It stays on every screen except survival mode, which has its own Call 911.

import { Floating, Icon } from './ui';

interface Props {
  menuOpen: boolean;
  onMenu: () => void;
  onHelp: () => void;
  hideHelp: boolean;
  onReport: () => void;
}

export default function TopBar({ menuOpen, onMenu, onHelp, hideHelp, onReport }: Props) {
  return (
    <Floating>
      <div className="topbar">
        {!hideHelp && (
          <button className="report-btn" type="button" aria-haspopup="dialog" aria-label="Report a crime that just happened" title="Report a crime that just happened" onClick={onReport}>
            <Icon name="flag" className="icon-sm" /><span>Report</span>
          </button>
        )}
        {!hideHelp && (
          <button className="help-btn" type="button" aria-haspopup="dialog" aria-label="Help: call 911, tell my people, or find a safe place" title="Help: call 911, tell my people, or find a safe place" onClick={onHelp}>
            <Icon name="lifebuoy" className="icon-sm" /><span>Help</span>
          </button>
        )}
        <button className="avatar" type="button" aria-haspopup="dialog" aria-expanded={menuOpen} aria-label="You: places and settings" title="Your places and settings" onClick={onMenu}>
          <Icon name="user" />
        </button>
      </div>
    </Floating>
  );
}
