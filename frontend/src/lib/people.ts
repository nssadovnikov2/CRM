import type { Appointment, AppointmentCustomer, AppointmentEmployee, Customer, Employee } from "@/types/api";

type PersonLike = {
  last_name: string;
  first_name: string;
  middle_name?: string | null;
};

/** «Ковалёва Алина Владимировна» */
export function fullNameOf(person: PersonLike): string {
  return [person.last_name, person.first_name, person.middle_name].filter(Boolean).join(" ");
}

/** «Ковалёва Алина» */
export function shortNameOf(person: Pick<PersonLike, "last_name" | "first_name">): string {
  return `${person.last_name} ${person.first_name}`;
}

/** «Ковалёва А. В.» */
export function compactNameOf(person: PersonLike): string {
  const initials = [person.first_name, person.middle_name]
    .filter((part): part is string => Boolean(part))
    .map((part) => `${part[0]}.`)
    .join(" ");
  return initials ? `${person.last_name} ${initials}` : person.last_name;
}

export function appointmentCustomerName(
  appointment: Pick<Appointment, "customer"> | { customer: AppointmentCustomer },
): string {
  return shortNameOf(appointment.customer);
}

export function appointmentEmployeeName(
  appointment: Pick<Appointment, "employee"> | { employee: AppointmentEmployee },
): string {
  return shortNameOf(appointment.employee);
}

export function customerShortName(customer: Pick<Customer, "last_name" | "first_name">): string {
  return shortNameOf(customer);
}

export function employeeShortName(employee: Pick<Employee, "last_name" | "first_name">): string {
  return shortNameOf(employee);
}

export function employeeFullName(employee: Employee): string {
  return fullNameOf(employee);
}
