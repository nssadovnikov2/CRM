import { create } from "zustand";

export interface NewAppointmentPreset {
  employeeId?: string;
  serviceId?: string;
  customerId?: string;
  dateKey?: string;
  startsAt?: string;
}

interface UiState {
  newAppointmentOpen: boolean;
  newAppointmentPreset: NewAppointmentPreset | null;
  activeAppointmentId: string | null;
  openNewAppointment: (preset?: NewAppointmentPreset) => void;
  closeNewAppointment: () => void;
  openAppointment: (id: string) => void;
  closeAppointment: () => void;
}

export const useUiStore = create<UiState>((set) => ({
  newAppointmentOpen: false,
  newAppointmentPreset: null,
  activeAppointmentId: null,
  openNewAppointment: (preset) => set({ newAppointmentOpen: true, newAppointmentPreset: preset ?? null }),
  closeNewAppointment: () => set({ newAppointmentOpen: false, newAppointmentPreset: null }),
  openAppointment: (id) => set({ activeAppointmentId: id }),
  closeAppointment: () => set({ activeAppointmentId: null }),
}));
