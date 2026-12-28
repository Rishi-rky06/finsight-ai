export const companyName = (id: string) => (id === 'tcs' ? 'TCS' : id.charAt(0).toUpperCase() + id.slice(1))
