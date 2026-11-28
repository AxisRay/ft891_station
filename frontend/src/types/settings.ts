export interface SdrFieldOption {
  value: number | string;
  label: string;
}
export interface SdrFieldSchema {
  key: string;
  label: string;
  hint?: string;
  type: 'bool' | 'select' | 'number';
  options?: SdrFieldOption[];
  min?: number;
  max?: number;
  step?: number;
  integer?: boolean;
  nullable?: boolean;
  default: boolean | number | string | null;
  disabled_when?: { field: string; equals: boolean | number | string };
}
export type ReceiverSettings = Record<string, number | boolean | string | null>;
export interface ReceiverState {
  driver?: string;
  settings: ReceiverSettings;
  schema?: SdrFieldSchema[];
  sdr: {
    online: boolean;
    driver?: string;
    name?: string;
    short_name?: string;
    frequency_ranges?: [number, number][];
    settings_schema?: SdrFieldSchema[];
    supported_rates?: number[];
    sample_rate?: number;
    usable_span?: number;
    iq_received_per_second?: number;
    iq_processed_per_second?: number;
    iq_queue_dropped?: number;
    iq_usb_dropped?: number;
    error?: string;
  };
  demo: boolean;
  transmit_enabled: boolean;
  transmit_trip: { id: string; reason: string } | null;
  transmit_configurable: boolean;
  station_mode: 'receive' | 'transceive';
  station_configurable: boolean;
}
export type BacklightField = 'key_backlight' | 'lcd_backlight' | 'tx_backlight';
export type MicSelectField = 'ssb_mic_select' | 'am_mic_select' | 'fm_mic_select';
export type MicSource = 'mic' | 'rear';
export interface RigProfileValues {
  key_backlight: number | null;
  lcd_backlight: number | null;
  tx_backlight: number | null;
  ssb_mic_select: MicSource | null;
  am_mic_select: MicSource | null;
  fm_mic_select: MicSource | null;
}
export interface RigProfiles {
  profiles: Record<'local' | 'remote', RigProfileValues>;
  actual: {
    dimmer: number[] | null;
    mic_select?: Partial<Record<MicSelectField, MicSource>> | null;
  };
  applied: [string, number] | null;
  active: 'local' | 'remote';
  revision: number;
  error: string;
  online: boolean;
  tx: boolean | null;
  demo: boolean;
}
export interface OutputSettings {
  device: string;
  configurable: boolean;
  mixer: { muted: boolean; percent: number; db: number } | null;
}
export interface AudioDeviceInfo {
  device: string;
  card_index: number;
  card_id: string;
  card_name: string;
  device_index: number;
  device_name: string;
  usb: boolean;
  label: string;
}
export interface AudioDevicesState {
  rx_device: string;
  tx_device: string;
  capture: AudioDeviceInfo[];
  playback: AudioDeviceInfo[];
  rx_status?: { online: boolean; error?: string };
  configurable: boolean;
  demo: boolean;
}
export interface Ft8Profile {
  callsign: string;
  grid: string;
  location: string;
  antenna: string;
  operator: string;
  equipment: string;
}
export interface Ft8Record {
  id?: number;
  utc: string;
  callsign: string;
  country: string;
  grid: string;
  location: string;
  antenna: string;
  equipment: string;
  frequency: number;
  power_w: number | null;
  power_raw: number | null;
  signal_snr: number | null;
  peer_snr: number | null;
  peer_grid: string;
  s_meter_raw: number | null;
  sent: string;
  received: string;
}
export interface CatEntry {
  time: number;
  command: string;
  phase: string;
  status: string;
  error?: string;
}
